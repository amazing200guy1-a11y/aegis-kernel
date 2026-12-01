use std::ffi::CStr;
use std::os::raw::c_char;

const NOISE_TERMS: [&str; 9] = [
    "sponsor",
    "sponsored",
    "subscribe",
    "podcast",
    "motley fool",
    "top 10 stocks",
    "click here",
    "webinar",
    "giveaway",
];

const HIGH_IMPACT_TERMS: [&str; 15] = [
    "fed",
    "fomc",
    "cpi",
    "inflation",
    "rate cut",
    "rate hike",
    "powell",
    "ecb",
    "nonfarm",
    "emergency",
    "flash crash",
    "liquidation",
    "yield",
    "central bank",
    "unwind",
];

#[repr(C)]
pub struct TriageScore {
    pub accepted: i32,
    pub impact_score: f64,
    pub fnv1a_hash: u64,
}

#[inline]
pub fn fnv1a_64(bytes: &[u8]) -> u64 {
    let mut hash: u64 = 0xcbf29ce484222325;
    for &b in bytes {
        hash ^= b.to_ascii_lowercase() as u64;
        hash = hash.wrapping_mul(0x100000001b3);
    }
    hash
}

pub fn score_headline_str(text: &str) -> TriageScore {
    let trimmed = text.trim();
    if trimmed.len() < 12 {
        return TriageScore {
            accepted: 0,
            impact_score: 0.0,
            fnv1a_hash: 0,
        };
    }

    let lower = trimmed.to_ascii_lowercase();
    if NOISE_TERMS.iter().any(|term| lower.contains(term)) {
        return TriageScore {
            accepted: 0,
            impact_score: 0.0,
            fnv1a_hash: fnv1a_64(trimmed.as_bytes()),
        };
    }

    let hits = HIGH_IMPACT_TERMS
        .iter()
        .filter(|term| lower.contains(*term))
        .count();
    let score = (0.35 + (hits as f64) * 0.22).min(1.0);

    TriageScore {
        accepted: 1,
        impact_score: score,
        fnv1a_hash: fnv1a_64(trimmed.as_bytes()),
    }
}

#[no_mangle]
pub extern "C" fn aegis_rust_score_headline(c_str_ptr: *const c_char) -> TriageScore {
    if c_str_ptr.is_null() {
        return TriageScore {
            accepted: 0,
            impact_score: 0.0,
            fnv1a_hash: 0,
        };
    }
    let c_str = unsafe { CStr::from_ptr(c_str_ptr) };
    match c_str.to_str() {
        Ok(s) => score_headline_str(s),
        Err(_) => TriageScore {
            accepted: 0,
            impact_score: 0.0,
            fnv1a_hash: 0,
        },
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn rejects_clickbait_noise() {
        let res = score_headline_str("Top 10 stocks to buy right now - Sponsored webinar");
        assert_eq!(res.accepted, 0);
    }

    #[test]
    fn prioritizes_macro_shock_headlines() {
        let res = score_headline_str("US Core CPI inflation beats estimates; Fed rate cut odds collapse");
        assert_eq!(res.accepted, 1);
        assert!(res.impact_score >= 0.75);
    }
}
