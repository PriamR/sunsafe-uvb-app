from __future__ import annotations

from dataclasses import dataclass


C_BURN = 60.0    # empirical constant: minutes to burn for Type-1 skin at UV 1
K_VITD = 400.0   # empirical constant: IU/hr for Type-1 skin at UV 1, full exposure

# MED-based skin multipliers (derived from Minimal Erythemal Dose literature)
# Type 1: MED ~200 J/m² → 1.0x (reference)
# Type 2: MED ~250 J/m² → 1.25x
# Type 3: MED ~350 J/m² → 1.75x
# Type 4: MED ~450 J/m² → 2.25x
# Type 5: MED ~600 J/m² → 3.0x
# Type 6: MED ~1000 J/m² → 5.0x
SKIN_MULTIPLIER = {
    1: 1.0,
    2: 1.25,
    3: 1.75,
    4: 2.25,
    5: 3.0,
    6: 5.0,
}


@dataclass(frozen=True)
class RiskResult:
    risk_level: str
    time_to_burn_minutes: float        # bare-skin burn time
    time_to_burn_spf_minutes: float    # burn time with SPF applied
    vitd_rate_iu_per_hour: float       # vitamin D rate without SPF (bare skin)
    vitd_rate_spf_iu_per_hour: float   # vitamin D rate with SPF applied
    safe_window_minutes: float         # 75% of bare-skin burn time
    vitd_in_safe_window_iu: float      # IU gained during the safe window
    recommendation: str                # human-friendly advice


def time_to_burn_minutes(
    uv_index: float, skin_multiplier: float, spf: int = 0, c_burn: float = C_BURN
) -> float:
    """Minutes until erythema.  SPF extends bare-skin time proportionally."""
    if uv_index <= 0:
        return float("inf")
    bare = (c_burn * skin_multiplier) / uv_index
    return bare * max(1, spf)


def vitamin_d_rate_iu_per_hour(
    uv_index: float,
    exposure_fraction: float,
    skin_multiplier: float,
    spf: int = 0,
    k_vitd: float = K_VITD,
) -> float:
    """IU per hour.  SPF blocks UVB — approx transmission = 1/max(1, SPF)."""
    if uv_index <= 0:
        return 0.0
    bare_rate = k_vitd * uv_index * exposure_fraction * (1.0 / skin_multiplier)
    spf_factor = 1.0 / max(1, spf)
    return max(0.0, bare_rate * spf_factor)


def risk_level_from_burn_time(minutes: float) -> str:
    if minutes == float("inf"):
        return "No Immediate Burn Risk"
    if minutes <= 15:
        return "Extreme"
    if minutes <= 30:
        return "Very High"
    if minutes <= 60:
        return "High"
    if minutes <= 120:
        return "Moderate"
    return "Low"


def _build_recommendation(
    uv_index: float, burn_bare: float, safe_window: float,
    vitd_in_window: float, spf: int,
) -> str:
    """Context-aware advice balancing sunburn risk and vitamin-D opportunity."""
    if uv_index <= 0:
        return "No UV detected — vitamin D production unlikely. Consider dietary sources or supplements."
    if burn_bare == float("inf"):
        return "UV is negligible — safe to be outdoors, but vitamin D production will be very low."

    # Safe-window message
    if safe_window >= 60:
        time_msg = f"You can safely spend ~{safe_window:.0f} min in the sun without sunscreen"
    elif safe_window >= 10:
        time_msg = f"You have a ~{safe_window:.0f} min safe window without sunscreen"
    else:
        time_msg = f"Very short safe window (~{safe_window:.0f} min) — apply sunscreen immediately"

    # Vitamin-D message
    if vitd_in_window >= 600:
        vd_msg = f"gaining ~{vitd_in_window:.0f} IU of vitamin D (above daily minimum)."
    elif vitd_in_window >= 200:
        vd_msg = f"gaining ~{vitd_in_window:.0f} IU of vitamin D."
    else:
        vd_msg = f"but only ~{vitd_in_window:.0f} IU of vitamin D — consider supplements."

    advice = f"{time_msg}, {vd_msg}"

    # UV-tier tips
    if uv_index >= 8:
        advice += " UV is extreme — seek shade between 11 AM–3 PM and use SPF 50+."
    elif uv_index >= 6:
        advice += " Apply SPF 30+ for longer exposure."
    elif uv_index >= 3:
        if spf == 0:
            advice += " This is an ideal UV range for vitamin D — short unprotected exposure is beneficial."
        else:
            advice += f" With SPF {spf}, vitamin D production is reduced — consider brief unprotected exposure first."

    return advice


def estimate_risk(
    uv_index: float, skin_type: int, exposure_fraction: float, spf: int = 0,
) -> RiskResult:
    if skin_type not in SKIN_MULTIPLIER:
        raise ValueError(f"Unsupported skin type: {skin_type}. Expected one of {sorted(SKIN_MULTIPLIER.keys())}")

    clipped_uv = max(0.0, uv_index)
    clipped_exposure = min(max(exposure_fraction, 0.0), 1.0)
    clipped_spf = max(0, min(spf, 100))
    skin_mult = SKIN_MULTIPLIER[skin_type]

    burn_bare = time_to_burn_minutes(clipped_uv, skin_mult, spf=0)
    burn_spf = time_to_burn_minutes(clipped_uv, skin_mult, spf=clipped_spf)
    vitd_bare = vitamin_d_rate_iu_per_hour(clipped_uv, clipped_exposure, skin_mult, spf=0)
    vitd_spf = vitamin_d_rate_iu_per_hour(clipped_uv, clipped_exposure, skin_mult, spf=clipped_spf)
    risk_level = risk_level_from_burn_time(burn_bare)

    safe_window = burn_bare * 0.75 if burn_bare != float("inf") else float("inf")
    vitd_in_window = vitd_bare * (safe_window / 60.0) if safe_window != float("inf") else 0.0

    recommendation = _build_recommendation(clipped_uv, burn_bare, safe_window, vitd_in_window, clipped_spf)

    return RiskResult(
        risk_level=risk_level,
        time_to_burn_minutes=burn_bare,
        time_to_burn_spf_minutes=burn_spf,
        vitd_rate_iu_per_hour=vitd_bare,
        vitd_rate_spf_iu_per_hour=vitd_spf,
        safe_window_minutes=safe_window,
        vitd_in_safe_window_iu=vitd_in_window,
        recommendation=recommendation,
    )
