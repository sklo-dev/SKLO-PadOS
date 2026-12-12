// SPDX-License-Identifier: GPL-2.0-or-later
.pragma library

// Presentation only; storage, civil-time input and durations stay 24-hour.
function format(value, format24) {
    if (typeof value !== "string" || !/^([01][0-9]|2[0-3]):[0-5][0-9]$/.test(value))
        return value || ""
    if (format24) return value
    const hour=Number(value.slice(0,2))
    return String(hour%12||12)+value.slice(2)+(hour<12?" AM":" PM")
}
