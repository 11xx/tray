// Item IDs: YYYYMMDDTHHMMSSZ-xxxx, the UTC capture time and four characters
// of lowercase Crockford base32, which leaves out i, l, o and u, drawn from
// crypto.getRandomValues. The service accepts any tail of [0-9a-z].

const ALPHABET = "0123456789abcdefghjkmnpqrstvwxyz";

// 256 is a multiple of 32, so a byte modulo 32 draws every character equally.
function suffix() {
  let out = "";
  for (const byte of crypto.getRandomValues(new Uint8Array(4))) out += ALPHABET[byte % 32];
  return out;
}

/** The ID for a capture made at DATE. */
export function mintId(date) {
  const stamp = date.toISOString().replace(/[-:]/g, "").replace(/\.\d+Z$/, "Z");
  return `${stamp}-${suffix()}`;
}
