"""Controlled API data for the browser test; never initializes a real provider."""
import asyncio
import copy
import json
from pathlib import Path

from tests.loop.test_playground import PlaygroundTests


async def main():
    fixture = PlaygroundTests()
    await fixture.asyncSetUp()
    try:
        catalog = fixture.catalog
        baseline = (await fixture.send(plan="baseline")).json()
        materials = copy.deepcopy(fixture.inputs["materials"])
        materials[0]["text"] = "本案合同约定的交付日期为2028年3月5日。<img src=x onerror=alert(1)>"
        edited = (await fixture.send(materials=materials)).json()
        answer = (await fixture.send(action="answer", materials=materials)).json()
        materials[0]["enabled"] = False
        disabled = (await fixture.send(materials=materials)).json()
        state = fixture.service.view()
        state.update(runs=[], events=[])
        data = {"state": state, "catalog": catalog, "baseline": baseline,
                "edited": edited, "answer": answer, "disabled": disabled}
        Path(".cache/playground-browser-fixture.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        print("Prepared controlled playground browser data; no real model calls.")
    finally:
        await fixture.asyncTearDown()


if __name__ == "__main__":
    asyncio.run(main())
