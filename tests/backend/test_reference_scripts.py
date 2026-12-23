import json
import threading
import time
from collections import Counter
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from types import SimpleNamespace
from unittest.mock import patch

import httpx2
import pytest
from blockfrost import ApiError
from iagon_insight_client import AuthenticatedClient
from iagon_insight_client.api.insight_scripts import get_scripts_script_hash
from pycardano import NativeScript, script_hash

from pccontext import BlockFrostChainContext, IagonInsightChainContext, Network
from pccontext.backend import _reference_scripts
from pccontext.backend._reference_scripts import ReferenceScripts
from pccontext.exceptions import IagonInsightError


class _Refused(Exception):
    def __init__(self, status_code):
        self.status_code = status_code


@pytest.fixture
def waits():
    """The waits asked for, on a clock that only they move."""
    clock = SimpleNamespace(now=100.0, waits=[])

    def sleep(seconds):
        clock.waits.append(round(seconds, 3))
        clock.now += seconds

    fake = SimpleNamespace(sleep=sleep, monotonic=lambda: clock.now)
    with patch.object(_reference_scripts, "time", fake):
        yield clock.waits


def test_each_script_is_read_once():
    asked = Counter()

    def fetch(name):
        asked[name] += 1
        return name.upper()

    scripts = ReferenceScripts(fetch)
    assert scripts.read(["a", "b", "a"]) == {"a": "A", "b": "B"}
    assert scripts.read(["b", "c"]) == {"b": "B", "c": "C"}
    assert scripts.read([]) == {}
    assert asked == {"a": 1, "b": 1, "c": 1}


def test_more_scripts_than_the_cache_holds_all_come_back():
    names = [str(i) for i in range(50)]
    assert ReferenceScripts(int, maxsize=3).read(names) == {name: int(name) for name in names}


def test_scripts_are_read_several_at_a_time():
    together = threading.Barrier(_reference_scripts.WORKERS, timeout=5)

    def fetch(name):
        together.wait()
        return name

    names = [str(i) for i in range(_reference_scripts.WORKERS)]
    assert len(ReferenceScripts(fetch).read(names)) == len(names)


def test_too_many_requests_is_tried_again(waits):
    answers = iter([_Refused(429), _Refused(429), "script"])

    def fetch(_):
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    assert ReferenceScripts(fetch).read(["a"]) == {"a": "script"}
    assert waits == [1, 2]


def _limited(headers):
    """As the Blockfrost SDK raises it when the body is not JSON."""
    response = SimpleNamespace(headers=headers, status_code=429, json=lambda: json.loads(""))
    return ApiError(response)


@pytest.mark.parametrize(
    "headers,wait", [({"Retry-After": "52"}, 52), ({"Retry-After": "9999"}, 120), ({"Retry-After": "soon"}, 1), ({}, 1)]
)
def test_the_service_says_how_long_to_wait(waits, headers, wait):
    answers = iter([_limited(headers), "script"])

    def fetch(_):
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    assert ReferenceScripts(fetch).read(["a"]) == {"a": "script"}
    assert waits == [wait]


@pytest.mark.parametrize("status,attempts", [(429, 8), (500, 1)])
def test_a_lasting_failure_is_raised(waits, status, attempts):
    asked = []

    def fetch(name):
        asked.append(name)
        raise _Refused(status)

    with pytest.raises(_Refused):
        ReferenceScripts(fetch).read(["a"])
    assert len(asked) == attempts


def test_the_service_may_name_a_date(waits):
    until = format_datetime(datetime.now(UTC) + timedelta(seconds=30), usegmt=True)
    answers = iter([_limited({"Retry-After": until}), "script"])

    def fetch(_):
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    ReferenceScripts(fetch).read(["a"])
    assert 28 <= waits[0] <= 30


def test_a_wait_put_off_meanwhile_is_waited_out(waits):
    scripts = ReferenceScripts(str)
    scripts._resume_at = 110.0
    sleep = _reference_scripts.time.sleep

    def put_off(seconds):
        sleep(seconds)
        if len(waits) == 1:
            scripts._resume_at = 125.0

    _reference_scripts.time.sleep = put_off
    scripts.read(["a"])
    assert waits == [10, 15]


def test_scripts_read_before_a_failure_are_kept():
    asked = Counter()

    def fetch(name):
        asked[name] += 1
        if name == "bad":
            time.sleep(0.05)
            raise _Refused(500)
        return name

    scripts = ReferenceScripts(fetch)
    for _ in range(2):
        with pytest.raises(_Refused):
            scripts.read(["a", "b", "bad"])
    assert asked == {"a": 1, "b": 1, "bad": 2}


def test_iagon_says_how_long_to_wait(waits):
    asked = []

    def answer(request):
        asked.append(request)
        if len(asked) == 1:
            return httpx2.Response(429, headers={"Retry-After": "7"}, text="slow down")
        return httpx2.Response(200, json={"success": True, "data": {"type": "plutusV2"}})

    client = AuthenticatedClient(
        base_url="https://preprod.insight.iagon.com",
        token="iagi_fake",
        httpx_args={"transport": httpx2.MockTransport(answer)},
    )
    context = IagonInsightChainContext(api_key="iagi_fake", network=Network.PREPROD, client=client)
    context._script = lambda wanted: context._data("script", get_scripts_script_hash, wanted)["type"]
    assert context._reference_scripts.read(["00" * 28]) == {"00" * 28: "plutusV2"}
    assert waits == [7]


def test_a_failure_stops_the_rest():
    asked = []

    def fetch(name):
        asked.append(name)
        time.sleep(0.01)
        raise _Refused(500)

    with pytest.raises(_Refused):
        ReferenceScripts(fetch).read([str(i) for i in range(500)])
    assert len(asked) < 500


def test_iagon_errors_carry_the_status():
    assert IagonInsightError("no", status_code=429).status_code == 429
    assert IagonInsightError("no").status_code is None


def test_blockfrost_address_gives_each_output_its_own_script():
    natives = [NativeScript.from_dict({"type": "after", "slot": slot}) for slot in range(20)]
    by_hash = {str(script_hash(native)): native for native in natives}
    hashes = [*by_hash, None, *by_hash]
    rows = [
        SimpleNamespace(
            tx_hash="cd" * 32,
            output_index=i,
            amount=[SimpleNamespace(unit="lovelace", quantity="1")],
            data_hash=None,
            inline_datum=None,
            reference_script_hash=wanted,
        )
        for i, wanted in enumerate(hashes)
    ]
    with patch("pccontext.backend.blockfrost.BlockFrostApi") as api:
        api.return_value.address_utxos.return_value = rows
        api.return_value.script.side_effect = lambda _: SimpleNamespace(type="timelock")
        api.return_value.script_json.side_effect = lambda wanted, **_: {"json": by_hash[wanted].to_dict()}
        context = BlockFrostChainContext("previewKey")
        utxos = context.utxos("addr_test1wqvxuvh64q9zdqgrjt76d42eclk5wgdxtnsun4808cwg0dqxy2mj0")
    found = [u.output.script and str(script_hash(u.output.script)) for u in utxos]
    assert found == hashes
    assert api.return_value.script_json.call_count == 20


def test_blockfrost_address_listing_waits_too(waits):
    with patch("pccontext.backend.blockfrost.BlockFrostApi") as api:
        api.return_value.address_utxos.side_effect = [_limited({"Retry-After": "52"}), []]
        context = BlockFrostChainContext("previewKey")
        assert context.utxos("addr_test1wqvxuvh64q9zdqgrjt76d42eclk5wgdxtnsun4808cwg0dqxy2mj0") == []
    assert waits == [52]
