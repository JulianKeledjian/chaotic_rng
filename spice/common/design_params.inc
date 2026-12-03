* PDK-independent starting parameters. Replace during porting.
.param VDD_NOM=1.8
.param LMIN=0.13u
.param WN_UNIT=1u
.param WP_UNIT=2u
.param W_REGEN_N=2.5u
.param W_REGEN_P=5u
.param W_INPUT=4u
* Revision 13: input-pair length and the integrator update sources as parameters (defaults = the
* original sizes; the digital-system macro overrides them in configs/digital_system.json).
.param L_INPUT={LMIN}
.param W_ICS={6*WP_UNIT}
.param L_ICS={LMIN}
.param W_SWITCH=2u
.param W_TAIL=2u
.param R_DEG=2k
.param C_STATE=200f
.param C_LATCH=20f
.param C_COMP=100f
.param R_ZERO=5k
.param C_CM=200f
.param R_CM_DEG=2k
.param C_ACC=500f
.param R_HOLD_DEG=2k
.param R_BIAS=900k
.param R_TRIM=8Meg
.param R_SC=1.8Meg
.param R_REF=10k
