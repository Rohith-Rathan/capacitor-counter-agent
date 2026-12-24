"""Output layer. POC: simulated command only — no PLC, no motor, no I/O of any kind.

A future PlcOutputAdapter implements the same protocol; the inspection engine is untouched.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol

from app.core.schemas import MotorCommand, Status


@dataclass(frozen=True)
class CommandRecord:
    command: MotorCommand
    control_mode: Literal["SIMULATED"] = "SIMULATED"


class OutputAdapter(Protocol):
    def send(self, status: Status) -> CommandRecord: ...


class SimulatedOutputAdapter:
    """PASS -> PROCEED; FAIL / UNCERTAIN -> STOP. Performs no I/O."""

    def send(self, status: Status) -> CommandRecord:
        command = MotorCommand.PROCEED if status == Status.PASS else MotorCommand.STOP
        return CommandRecord(command=command)
