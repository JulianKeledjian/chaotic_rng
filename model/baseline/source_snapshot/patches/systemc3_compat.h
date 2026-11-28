#ifndef TOF_SYSTEMC3_COMPAT_H
#define TOF_SYSTEMC3_COMPAT_H
/*
 * Compatibility shim for building SystemC-AMS 2.3.4 against SystemC 3.0.2.
 *
 * SystemC 3.0 removed the helper sc_dt::uint64_to_double(), which SystemC-AMS
 * 2.3.4 still calls in scams/impl/core/sca_signed_time.cpp.  Rather than
 * editing the vendored AMS sources, this header is force-included into every
 * AMS translation unit via -include (see build_libs.sh).
 *
 * It is deliberately self-contained (no #include of any SystemC header): the
 * autoconf compiler probes run before the SystemC include path is in CPPFLAGS,
 * so a shim that pulled in <sysc/...> would make every probe fail and configure
 * would conclude "compiler not supported".
 *
 * sc_dt::uint64 is `unsigned long long` in SystemC 3.0.2
 * (sysc/datatypes/int/sc_nbdefs.h:217), so this overload matches exactly.
 */
namespace sc_dt {
inline double uint64_to_double(unsigned long long v) { return static_cast<double>(v); }
}
#endif /* TOF_SYSTEMC3_COMPAT_H */
