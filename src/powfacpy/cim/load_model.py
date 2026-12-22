"""CIM package LoadModel: `ConformLoad`, `NonConformLoad` (the `EnergyConsumer` subclasses of loads) and `LoadResponseCharacteristic` (the voltage dependence of a load).

PowerFactory models the voltage dependence of a load in its load type (`TypLod`) with three terms, `P = P0 * (aP * u^e_aP + bP * u^e_bP + cP * u^e_cP)` with `cP = 1 - aP - bP` (the same for Q). Its CGMES export gives a load response characteristic per load type:

- an exponent model (`exponentModel` true, `pVoltageExponent`, `qVoltageExponent`) if P and Q each have a single term (one nonzero coefficient), with that term's exponent;
- else a ZIP model: each term's coefficient counts as constant power if its exponent is 0, constant current if it is 1, and constant impedance for any other exponent (also e.g. 1.6).

The frequency dependence of the load type (`kpf`, `kqf`) is not exported, and neither are the load groups and areas PowerFactory derives for the export. The mapping follows PowerFactory's own CGMES 3.0 export (checked against it in `tests/cim/test_cim_export.py`).
"""

from __future__ import annotations

import math
from typing import Any, Literal

from powfacpy.cim.base import cim_attribute
from powfacpy.cim.core import DerivedIdentity
from powfacpy.cim.wires import EnergyConsumer

#: Coefficients of a load type with a smaller magnitude count as zero (PowerFactory stores single precision).
_ZERO_COEFFICIENT = 1e-6

#: Name of the load response characteristic PowerFactory exports for a load without a load type (constant impedance).
CONSTANT_IMPEDANCE_NAME = "LRC_ConstantImpedance"

ZipComponent = Literal["power", "current", "impedance"]


class ConformLoad(EnergyConsumer):
    """A load whose power follows the load scaling (`ElmLod` with "Adjusted by Load Scaling", `i_scale` 1)."""

    __slots__ = ()


class NonConformLoad(EnergyConsumer):
    """A load whose power does not follow the load scaling (`ElmLod` with `i_scale` 0)."""

    __slots__ = ()


def energy_consumer_class(obj: Any) -> type[EnergyConsumer]:
    """The view class of a load, as PowerFactory exports it: `ConformLoad` if it is adjusted by load scaling (`i_scale`), else `NonConformLoad`.

    Args:
        obj: The PowerFactory load (`ElmLod`).

    Returns:
        type[EnergyConsumer]: `ConformLoad` or `NonConformLoad`.
    """
    return ConformLoad if obj.i_scale else NonConformLoad


def _terms(load_type: Any, quantity: Literal["p", "q"]) -> list[tuple[float, float]]:
    """The voltage dependence terms of a load type: (coefficient, exponent) for the terms a, b and c of P or Q.

    Args:
        load_type: The load type (`TypLod`).

        quantity: "p" or "q".

    Returns:
        list[tuple[float, float]]: The three terms; the coefficient of the third is `1 - a - b`.
    """
    if quantity == "p":
        a, b, exponents = load_type.aP, load_type.bP, (load_type.kpu0, load_type.kpu1, load_type.kpu)
    else:
        a, b, exponents = load_type.aQ, load_type.bQ, (load_type.kqu0, load_type.kqu1, load_type.kqu)
    return list(zip((a, b, 1.0 - a - b), exponents))


def _single_term(terms: list[tuple[float, float]]) -> tuple[float, float] | None:
    """The only term with a nonzero coefficient, or None if there are several."""
    nonzero = [term for term in terms if abs(term[0]) > _ZERO_COEFFICIENT]
    return nonzero[0] if len(nonzero) == 1 else None


def _zip_component(exponent: float) -> ZipComponent:
    """The ZIP component PowerFactory exports a term with this exponent as: 0 constant power, 1 constant current, any other exponent constant impedance."""
    if math.isclose(exponent, 0.0, abs_tol=1e-6):
        return "power"
    if math.isclose(exponent, 1.0, abs_tol=1e-6):
        return "current"
    return "impedance"


class LoadResponseCharacteristic(DerivedIdentity):
    """The voltage dependence of a load (read-only), from its load type (`TypLod`), as PowerFactory exports it: an exponent model or a ZIP model, see the module docstring. A load without a load type is constant impedance.

    PowerFactory derives the mRID during the export (one characteristic per load type). Change the voltage dependence through the load type; it is shared by the loads using it.
    """

    __slots__ = ()

    @property
    def _type(self) -> Any:
        """The load type, or None."""
        return self._obj.typ_id

    @cim_attribute("EQ", source="typ_id.loc_name")
    def name(self) -> str:
        """Name: the load type's name; "LRC_ConstantImpedance" for a load without a type."""
        return self._type.loc_name if self._type is not None else CONSTANT_IMPEDANCE_NAME

    @cim_attribute("EQ", source="typ_id: one term with a nonzero coefficient for P and for Q")
    def exponentModel(self) -> bool:
        """Whether the characteristic is an exponent model (P and Q each have a single term) rather than a ZIP model."""
        load_type = self._type
        return load_type is not None and all(_single_term(_terms(load_type, quantity)) is not None for quantity in ("p", "q"))

    def _exponent(self, quantity: Literal["p", "q"]) -> float | None:
        """The voltage exponent of P or Q in an exponent model, else None."""
        if not self.exponentModel:
            return None
        return _single_term(_terms(self._type, quantity))[1]

    def _fraction(self, quantity: Literal["p", "q"], component: ZipComponent) -> float | None:
        """The fraction of P or Q that is constant power, current or impedance in a ZIP model, else None."""
        if self.exponentModel:
            return None
        if self._type is None:
            return 1.0 if component == "impedance" else 0.0
        return sum(coefficient for coefficient, exponent in _terms(self._type, quantity) if _zip_component(exponent) == component) + 0.0

    @cim_attribute("EQ", source="typ_id.kpu0/kpu1/kpu of the single term")
    def pVoltageExponent(self) -> float | None:
        """Exponent of the voltage dependence of P in an exponent model (e.g. 1 constant current, 2 constant impedance); None for a ZIP model."""
        return self._exponent("p")

    @cim_attribute("EQ", source="typ_id.kqu0/kqu1/kqu of the single term")
    def qVoltageExponent(self) -> float | None:
        """Exponent of the voltage dependence of Q in an exponent model; None for a ZIP model."""
        return self._exponent("q")

    @cim_attribute("EQ", source="typ_id: coefficients of P terms with exponent 0")
    def pConstantPower(self) -> float | None:
        """Fraction of P that is constant power in a ZIP model; None for an exponent model."""
        return self._fraction("p", "power")

    @cim_attribute("EQ", source="typ_id: coefficients of P terms with exponent 1")
    def pConstantCurrent(self) -> float | None:
        """Fraction of P that is constant current in a ZIP model; None for an exponent model."""
        return self._fraction("p", "current")

    @cim_attribute("EQ", source="typ_id: coefficients of P terms with other exponents")
    def pConstantImpedance(self) -> float | None:
        """Fraction of P that is constant impedance in a ZIP model (terms with an exponent other than 0 and 1); None for an exponent model."""
        return self._fraction("p", "impedance")

    @cim_attribute("EQ", source="typ_id: coefficients of Q terms with exponent 0")
    def qConstantPower(self) -> float | None:
        """Fraction of Q that is constant power in a ZIP model; None for an exponent model."""
        return self._fraction("q", "power")

    @cim_attribute("EQ", source="typ_id: coefficients of Q terms with exponent 1")
    def qConstantCurrent(self) -> float | None:
        """Fraction of Q that is constant current in a ZIP model; None for an exponent model."""
        return self._fraction("q", "current")

    @cim_attribute("EQ", source="typ_id: coefficients of Q terms with other exponents")
    def qConstantImpedance(self) -> float | None:
        """Fraction of Q that is constant impedance in a ZIP model (terms with an exponent other than 0 and 1); None for an exponent model."""
        return self._fraction("q", "impedance")
