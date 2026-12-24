import pytest

from app.core.output_adapter import SimulatedOutputAdapter
from app.core.schemas import MotorCommand, Status


@pytest.mark.parametrize(
    "status,expected",
    [
        (Status.PASS, MotorCommand.PROCEED),
        (Status.FAIL, MotorCommand.STOP),
        (Status.UNCERTAIN, MotorCommand.STOP),
    ],
)
def test_command_mapping(status, expected):
    record = SimulatedOutputAdapter().send(status)
    assert record.command == expected
    assert record.control_mode == "SIMULATED"


def test_only_pass_proceeds():
    adapter = SimulatedOutputAdapter()
    assert [s for s in Status if adapter.send(s).command == MotorCommand.PROCEED] == [Status.PASS]
