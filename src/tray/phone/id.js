// Item IDs: YYYYMMDDTHHMMSSZ-xxxx, the UTC capture time and four characters
// from [0-9a-z] drawn from crypto.getRandomValues.

const ALPHABET = "0123456789abcdefghijklmnopqrstuvwxyz";
// The largest multiple of 36 a byte can hold; bytes at or above it are
// redrawn so every character is equally likely.
const LIMIT = 252;

function suffix() {
  let out = "";
  while (out.length < 4) {
    for (const byte of crypto.getRandomValues(new Uint8Array(8))) {
      if (byte < LIMIT && out.length < 4) out += ALPHABET[byte % 36];
    }
  }
  return out;
}

/** The ID for a capture made at DATE. */
export function mintId(date) {
  const stamp = date.toISOString().replace(/[-:]/g, "").replace(/\.\d+Z$/, "Z");
  return `${stamp}-${suffix()}`;
}
