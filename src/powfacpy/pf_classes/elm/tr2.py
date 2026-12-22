from __future__ import annotations

import math

from powfacpy import cim
from powfacpy.pf_classes.protocols import ElmTr2
from powfacpy.pf_classes.elm.elm_base import ElmBase, TypedElementBase


class TransformerTwoWinding(ElmBase, TypedElementBase):
    """Wrapper for `ElmTr2` (two-winding transformer).

    The rating and the impedance live on the `TypTr2` type, which is often shared across several transformers. The shared-type handling comes from `TypedElementBase`: `make_type_private`, a `copy_shared_type` flag, and a raise when a type-changing setter would silently affect other transformers.

    Adds rating scaling (for rerating a plant equivalent together with its unit) and tap / ratio helpers.

    Note on the type's impedance: PowerFactory (checked with 2026) stores the positive sequence impedance as `r1pu` / `x1pu` (per unit of the rating) and derives `uktr`, `uktrr` and `pcutr` from them. Writing `uktr` or `uktrr` is ignored, and writing `pcutr` (even its current value) corrupts the impedance; write `r1pu` / `x1pu` instead (or use the `cim` view's `r` / `x`).
    """

    __slots__ = ()

    def __init__(self, obj: ElmTr2) -> None:
        """Wrap an `ElmTr2`."""
        super().__init__(obj)
        self._obj: ElmTr2

    def __new__(cls, *args, **kwargs) -> ElmTr2 | TransformerTwoWinding:
        """Implemented only to add type hints for the created instance."""
        instance = super().__new__(cls)
        return instance

    @property
    def cim(self) -> cim.PowerTransformer:
        """CIM / CGMES 3.0 view of the transformer (`powfacpy.cim.PowerTransformer`), e.g. `transformer.cim.PowerTransformerEnd[0].x` (ohm), `transformer.cim.PowerTransformerEnd[1].RatioTapChanger.step`."""
        return cim.PowerTransformer(self)

    # ---- rating / type --------------------------------------------------
    @property
    def rated_apparent_power(self) -> float:
        """Rated apparent power [MVA] (parallel transformers included)."""
        return self._obj.typ_id.strn * self._obj.ntnum

    def get_transformers_sharing_type(self) -> list[ElmTr2]:
        """Other calculation-relevant `ElmTr2` that use the same `TypTr2`; changing the type in place (e.g. its rated power) would affect all of them. Same as `get_elements_sharing_type`.

        Returns:
            list[ElmTr2]: The other transformers.
        """
        return self.get_elements_sharing_type()

    def set_rated_apparent_power(
        self, apparent_power: float, *, copy_shared_type: bool = False
    ) -> None:
        """Set the rated apparent power [MVA] (`TypTr2.strn`).

        The per-unit impedance (`r1pu`, `x1pu`, so also the short-circuit voltage `uktr`) and the no-load current (`curmg` %) are kept, and the copper / iron losses (`pcutr`, `pfe`, in kW) are scaled with the rating, so the per-unit impedance and losses are preserved on the new rating.

        Args:
            apparent_power: new rating; `strn` is set to `apparent_power / ntnum`.

            copy_shared_type: give the transformer a private copy of its type before changing the rating (required when the type is shared).
        """
        transformer_type = self._writable_type(copy_shared_type)
        old = transformer_type.strn * self._obj.ntnum
        copper_losses = transformer_type.pcutr
        transformer_type.strn = apparent_power / self._obj.ntnum
        if old:
            ratio = apparent_power / old
            # PowerFactory derives the copper losses from the per-unit resistance, so they follow the rating; write them only if they did not (writing them corrupts the impedance where they are derived).
            if not math.isclose(transformer_type.pcutr, copper_losses * ratio, rel_tol=1e-5, abs_tol=1e-9):
                transformer_type.pcutr = copper_losses * ratio
            transformer_type.pfe = transformer_type.pfe * ratio

    def scale_rated_apparent_power(
        self, factor: float, *, copy_shared_type: bool = False
    ) -> None:
        """Scale the rated apparent power by `factor` (see `set_rated_apparent_power`)."""
        self.set_rated_apparent_power(
            self.rated_apparent_power * factor, copy_shared_type=copy_shared_type
        )

    # ---- tap / ratio --------------------------------------------------
    @property
    def tap_position(self) -> int:
        """Tap-changer 1 position (`nntap`)."""
        return self._obj.nntap

    @tap_position.setter
    def tap_position(self, position: int) -> None:
        """Set the tap-changer 1 position (`nntap`), not clamped (see `set_tap_position`)."""
        self._obj.nntap = position

    @property
    def neutral_tap_position(self) -> int:
        """Neutral tap position (`TypTr2.nntap0`)."""
        return self._obj.typ_id.nntap0

    @property
    def tap_range(self) -> tuple[int, int]:
        """(min, max) tap position (`TypTr2.ntpmn`, `TypTr2.ntpmx`)."""
        transformer_type = self._obj.typ_id
        return transformer_type.ntpmn, transformer_type.ntpmx

    @property
    def tap_step_percent(self) -> float:
        """Voltage change per tap step [%] (`TypTr2.dutap`)."""
        return self._obj.typ_id.dutap

    @property
    def tap_side(self) -> str:
        """Side the tap changer acts on: ``"HV"`` or ``"LV"`` (`TypTr2.tap_side`)."""
        return "HV" if self._obj.typ_id.tap_side == 0 else "LV"

    @property
    def nominal_voltage_ratio(self) -> float:
        """`utrn_h / utrn_l` [-] (nominal, ignoring the tap position)."""
        transformer_type = self._obj.typ_id
        return transformer_type.utrn_h / transformer_type.utrn_l

    @property
    def voltage_ratio(self) -> float:
        """Off-nominal voltage ratio [-] including the current tap position.

        Assumes a ratio-type tap changer (`tapchtype = 0`).
        """
        transformer_type = self._obj.typ_id
        tap_factor = 1.0 + (
            (self._obj.nntap - transformer_type.nntap0)
            * transformer_type.dutap
            / 100.0
        )
        if transformer_type.tap_side == 0:  # HV
            return (transformer_type.utrn_h * tap_factor) / transformer_type.utrn_l
        return transformer_type.utrn_h / (transformer_type.utrn_l * tap_factor)

    def set_tap_position(self, position: int) -> None:
        """Set the tap-changer 1 position (`nntap`), clamped to the type's range."""
        low, high = self.tap_range
        self._obj.nntap = max(low, min(high, position))

    def reset_tap(self) -> None:
        """Set the tap to its neutral position (`TypTr2.nntap0`)."""
        self._obj.nntap = self._obj.typ_id.nntap0

    def set_automatic_tap_control(self, enabled: bool) -> None:
        """Enable / disable the automatic tap changer (`ElmTr2.ntrcn`)."""
        self._obj.ntrcn = 1 if enabled else 0
