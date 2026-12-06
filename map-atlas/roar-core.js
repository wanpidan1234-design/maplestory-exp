(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.AtlasRoar = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  // Convert render-coordinate offsets independently on each axis. Half-size
  // previews can round odd render dimensions, so a constant 0.5 is not exact.
  function geometry(spot, image, range) {
    if (!spot || !image || !range) return null;
    const values = [spot.render_width, spot.render_height, image.width, image.height];
    if (!values.every(v => Number.isFinite(v) && v > 0) ||
        ![spot.x, spot.y, range.left, range.right, range.top, range.bottom].every(Number.isFinite) ||
        spot.x < 0 || spot.y < 0 || spot.x > spot.render_width || spot.y > spot.render_height ||
        range.right <= range.left || range.bottom <= range.top) return null;
    const sx = image.width / spot.render_width, sy = image.height / spot.render_height;
    const anchor = { x: spot.x * sx, y: spot.y * sy };
    const rect = { x: (spot.x + range.left) * sx, y: (spot.y + range.top) * sy,
      width: (range.right - range.left) * sx, height: (range.bottom - range.top) * sy };
    return { anchor, rect, focus: { x: rect.x - 80 * sx, y: rect.y - 80 * sy,
      width: rect.width + 160 * sx, height: rect.height + 160 * sy } };
  }
  return { geometry };
});
