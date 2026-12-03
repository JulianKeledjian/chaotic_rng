"""Selected architecture must contain one analogue source and no SC circuit."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from build_digital_system import build, TOP
from gf180_port import audit_dimensions
from rng_spi import frame, RNG, tails, noise_monitor, mu_control, coarse_trim, TAIL_AM_BM, DEFAULT_TAILS, RESET_MU
from rng_spi import peak_trim, peak_trim_bank1, cal_targets, RESET_PEAK, RESET_PEAK_B1, RESET_TARGETS


class DigitalExportTests(unittest.TestCase):
    def test_reduced_hierarchy_and_exact_rtl_pin_binding(self):
        with tempfile.TemporaryDirectory() as directory:
            out=Path(directory)
            manifest=build(out)
            self.assertEqual(build(out,check=True),manifest)
            text=(out/"chaotic_rng_analog.spice").read_text()
            for removed in ("SC_SLOW_TRIM","SC_LANE","HELD_GM","BIAS_REFS_V5","V5_CORE"):
                self.assertNotIn(removed,text)
            self.assertEqual(list(manifest["entry_points"]),[TOP])
            self.assertEqual(len(manifest["entry_points"][TOP]),134)   # rev 12: +21 controls, VREF_EXT, VBG; rev 13: +14
            gates=manifest["control_bus"]
            self.assertEqual(len(gates),107)
            # revision 13: the peak-trim controls follow (0..92 unchanged)
            self.assertEqual([gates[str(i)] for i in range(93,107)],
                             [f"PTP{k}" for k in range(7)]+[f"PTN{k}" for k in range(7)])
            self.assertIn("PEAK_TRIM",text)
            # revision 12 controls follow the revision-11 ones (0..71 unchanged)
            self.assertEqual([gates[str(i)] for i in range(67,93)],
                             ["TMR_EN","TMR_T0","TMR_T1","TMR_T2","TMR_PG"]+[f"TMR_F{k}" for k in range(5)]+
                             [f"STR_A{k}" for k in range(5)]+[f"STR_B{k}" for k in range(5)]+
                             ["BIAS_SEL","BIAS_SEL_B","REF_SEL","REF_SEL_B","CAL_Z","CAL_Z_B"])
            for cell in ("BIAS_REFS_V12","STRONGARM_FS","pnp_10p00x10p00","CAL_ZERO"):
                self.assertIn(cell,text)
            self.assertNotIn("BIAS_REFS_V4",text)
            self.assertEqual([gates[str(i)] for i in (0,1,21,23,65,66)],
                             ["PC_B","PHI_L","PHI_U","ACT_U","ET","ET_B"])
            # Segmented trim DAC: 5 binary bits, top 4 bits as 15 thermometer segments.
            self.assertEqual([gates[str(i)] for i in range(25,65)],
                             [f"SP{k}" for k in range(5)]+[f"SPT{j}" for j in range(15)]+
                             [f"SN{k}" for k in range(5)]+[f"SNT{j}" for j in range(15)])
            self.assertIn("SEGMENTED_TRIM_DAC",text)
            self.assertIn("XINT D_P D_N W_P W_N PHI_UG PHI_UG_B ACT_UG ACT_UG_B",text)  # fold one-shot gates the integration
            self.assertNotIn("BINARY_TRIM_DAC",text)
            audit=audit_dimensions(text,(TOP,))[TOP]
            # rev 12: +35 bias, +23 fold timer, +15 steering, +4 CAL_ZERO; rev 13: +74 PEAK_TRIM
            self.assertEqual(audit["mos_instances"],380)
            # rev 13 PEAK_TRIM: 27 BT copies, 2 PMOS mirror, 16 diode, 3 cascodes, 4 output switches,
            # 7 x (two inverters + four switches) = 56, 127 units: +235
            self.assertEqual(audit["parallel_mos_units"],3614)
            wrapper=(out/"chaotic_rng_system.v").read_text()
            for i,pin in gates.items():
                self.assertIn(f".{pin}(analog_ctrl[{i}])",wrapper)
            (out/"chaotic_rng_analog.spice").write_text(text+"* stale\n")
            with self.assertRaises(ValueError):build(out,check=True)


class SPIHostTests(unittest.TestCase):
    def test_frame_encoding_and_signed_coefficient_transfer(self):
        self.assertEqual(frame(0x24,0xff80,True),bytes.fromhex("a400ff8000000000"))
        self.assertEqual(frame(0),bytes(8))
        for address,value in ((128,0),(0,-1),(0,1<<24)):
            with self.assertRaises(ValueError):frame(address,value)
        transfers=[]
        def exchange(data):
            transfers.append(data)
            return bytes(8)
        driver=RNG(exchange)
        driver.coefficient(4,-128)
        self.assertEqual(transfers[-1],frame(0x24,0xff80,True))
        with self.assertRaises(ValueError):driver.coefficient(4,16385)
        driver.coefficient(0,32512)                    # w0 bound: +/-127 codes
        with self.assertRaises(ValueError):driver.coefficient(0,32513)
        with self.assertRaises(ValueError):driver.coefficient(1,25601)
        driver.stage(13,tails(first_fold=TAIL_AM_BM))   # revision-8 words are stageable
        driver.stage(27,mu_control(fine=3,steer=22,bias="reference",reference="external"))  # rev 12
        self.assertEqual(transfers[-1],frame(0x2b,0x1ec3,True))
        self.assertEqual(mu_control(),RESET_MU)
        driver.stage(28,coarse_trim())                                              # rev 12 word 28
        self.assertEqual(transfers[-1],frame(0x2c,0x4800,True))
        self.assertEqual(coarse_trim(-45,False),0x400|(-45&0x3ff))
        driver.stage(29,peak_trim(calibrate_peak=True,calibrate_mu=True))          # rev 13 words 29/30
        self.assertEqual(transfers[-1],frame(0x2d,0x071c1c,True))
        self.assertEqual(peak_trim(),RESET_PEAK)
        self.assertEqual(peak_trim(-5,9),0x0109fb)
        self.assertEqual(cal_targets(),RESET_TARGETS)     # 50 mV, mu 1.60 at the post-layout DAC scale
        self.assertEqual(cal_targets(skew=-5),0xb4ec1f)
        with self.assertRaises(ValueError):cal_targets(skew=8)
        with self.assertRaises(ValueError):peak_trim(-128)
        driver.stage(31,peak_trim_bank1(-3,7))                                     # rev 13 word 31
        self.assertEqual(transfers[-1],frame(0x2f,0x0007fd,True))
        self.assertEqual(peak_trim_bank1(),RESET_PEAK_B1)
        with self.assertRaises(ValueError):driver.stage(32,0)
        self.assertEqual(tails(),DEFAULT_TAILS)
        self.assertEqual(tails(first_fold=TAIL_AM_BM),0x4a14a1)
        self.assertEqual(noise_monitor(),0x3d1898)

    def test_pending_rejected_commit_and_acknowledgement(self):
        def driver(replies):
            values=iter(replies)
            return RNG(lambda request:bytes(4)+next(values).to_bytes(4,"big"))
        with self.assertRaises(RuntimeError):driver([1]).stage(0,0)
        with self.assertRaises(ValueError):driver([0,0,2]).commit()
        driver([0,0,1,4]).commit()


if __name__=="__main__":unittest.main()
