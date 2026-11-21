export function circularMidpoint(west, east) {
  const delta = ((east - west + 540) % 360 + 360) % 360 - 180;
  const midpoint = ((west + delta / 2 + 180) % 360 + 360) % 360 - 180;
  return midpoint === -180 && west > 0 && east < 0 ? 180 : midpoint;
}
