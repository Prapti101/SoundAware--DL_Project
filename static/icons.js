// Simple coloured SVG icons for each sound type.
const ICONS = {
  doorbell: (c) => `<svg viewBox="0 0 64 64"><g stroke="${c}" stroke-width="3.5" stroke-linecap="round"><path d="M10 14l5 4M54 14l-5 4M6 28h6M52 28h6"/></g>
    <path d="M32 9a3 3 0 0 1 3 3v2c8 2 13 9 13 18v10l5 6H11l5-6V32c0-9 5-16 13-18v-2a3 3 0 0 1 3-3z" fill="${c}"/>
    <rect x="10" y="47" width="44" height="5" rx="2.5" fill="${c}" opacity=".85"/><circle cx="32" cy="56" r="5" fill="${c}"/></svg>`,
  knock: (c) => `<svg viewBox="0 0 64 64"><rect x="14" y="6" width="30" height="54" rx="3" fill="${c}" opacity=".9"/>
    <rect x="19" y="11" width="20" height="18" rx="2" fill="#fff" opacity=".35"/><circle cx="38" cy="36" r="2.5" fill="#fff"/>
    <g stroke="${c}" stroke-width="3.5" stroke-linecap="round"><path d="M50 20l8-4M50 30h9M50 40l8 4"/></g></svg>`,
  baby_cry: (c) => `<svg viewBox="0 0 64 64"><circle cx="32" cy="34" r="22" fill="${c}"/><path d="M28 12c2-5 8-5 9 0" stroke="${c}" stroke-width="3" fill="none"/>
    <path d="M21 30l6 2M43 30l-6 2" stroke="#fff" stroke-width="3" stroke-linecap="round"/>
    <ellipse cx="32" cy="44" rx="6" ry="5" fill="#fff"/><path d="M19 36v7M45 36v7" stroke="#bfe3ff" stroke-width="3" stroke-linecap="round"/></svg>`,
  smoke_alarm: (c) => `<svg viewBox="0 0 64 64"><ellipse cx="32" cy="20" rx="24" ry="8" fill="${c}"/><rect x="8" y="20" width="48" height="8" fill="${c}"/>
    <ellipse cx="32" cy="28" rx="24" ry="8" fill="${c}" opacity=".8"/><circle cx="32" cy="27" r="3" fill="#fff"/>
    <g fill="none" stroke="${c}" stroke-width="3.5" stroke-linecap="round"><path d="M22 42c3 4 3 8 0 12M32 42c3 4 3 8 0 12M42 42c3 4 3 8 0 12"/></g></svg>`,
  siren: (c) => `<svg viewBox="0 0 64 64"><path d="M18 46V32a14 14 0 0 1 28 0v14z" fill="${c}"/><rect x="12" y="46" width="40" height="8" rx="2" fill="${c}" opacity=".85"/>
    <path d="M26 32a6 6 0 0 1 6-6" stroke="#fff" stroke-width="3" fill="none" stroke-linecap="round"/>
    <g stroke="${c}" stroke-width="3.5" stroke-linecap="round"><path d="M32 4v7M10 12l5 5M54 12l-5 5M4 30h6M54 30h6"/></g></svg>`,
  custom: (c) => `<svg viewBox="0 0 64 64"><g fill="${c}"><rect x="8" y="26" width="6" height="12" rx="3"/><rect x="18" y="18" width="6" height="28" rx="3"/><rect x="28" y="10" width="6" height="44" rx="3"/><rect x="38" y="20" width="6" height="24" rx="3"/><rect x="48" y="27" width="6" height="10" rx="3"/></g></svg>`,
  quiet: (c) => `<svg viewBox="0 0 64 64"><path d="M32 9a3 3 0 0 1 3 3v2c8 2 13 9 13 18v10l5 6H11l5-6V32c0-9 5-16 13-18v-2a3 3 0 0 1 3-3z" fill="${c}" opacity=".55"/><circle cx="32" cy="56" r="5" fill="${c}" opacity=".55"/></svg>`,
};
function iconFor(key, color) {
  const f = ICONS[key] || ICONS.custom;
  return f(color || "#8B5CF6");
}
