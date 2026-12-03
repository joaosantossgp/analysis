# Hairline kernel (vendored)

`kernel.js` is the drawing kernel of [`@lucasmarkes/hairline`](https://github.com/lucasmarkes/hairline)
(MIT, see `LICENSE` here), as shipped by the `hairline-create` skill
(`sha256:346b48bdef2cdfafd5343eba01494255cf75f9c078e6fcd1aafc62bab62980a1`, the hash on its first line).
It is vendored instead of installed because the app's figures are its own and
are not among the package's six.

The only change to the file is its last line, `export default HL;`. To update,
replace everything above that line with the new kernel and keep the export.

A figure is a plain JavaScript module that imports `HL` from here and
default-exports `{ name, means, rules, range, tour, mount }`, for example
`components/home/board.figure.js`. To redraw or check one with the skill's
bench, swap that import for the skill's global `HL` and the `export default`
for a `hairline({ … })` call, as the note at the top of the figure says.
