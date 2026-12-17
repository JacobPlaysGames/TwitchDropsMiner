from __future__ import annotations

import asyncio
import io
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image as Image_module

import cache
from cache import ImageCache, ImageHash
from constants import URLType


URL = URLType("https://example.test/image.png")


class _FakePhotoImage:
    def __init__(self, master=None, image=None):
        self.image = image


class _FakeResponse:
    def __init__(self, status: int, data: bytes = b""):
        self.status = status
        self.data = data

    async def read(self) -> bytes:
        return self.data

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc_info):
        return False


class _FakeTwitch:
    def __init__(self, status: int, data: bytes = b""):
        self.status = status
        self.data = data
        self.requests = 0

    def request(self, method: str, url: str):
        self.requests += 1
        return _FakeResponse(self.status, self.data)


def _png_bytes(color: tuple[int, int, int]) -> bytes:
    buffer = io.BytesIO()
    Image_module.new("RGB", (10, 10), color).save(buffer, format="PNG")
    return buffer.getvalue()


class ImageCacheTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self._temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp_dir.cleanup)
        self.cache_path = Path(self._temp_dir.name)

    def _make_cache(self, twitch: _FakeTwitch) -> ImageCache:
        patcher = patch.multiple(
            cache,
            CACHE_PATH=self.cache_path,
            CACHE_DB=self.cache_path / "mapping.json",
            PhotoImage=_FakePhotoImage,
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        return ImageCache(SimpleNamespace(_root=object(), _twitch=twitch))

    async def test_expired_entry_is_refetched_during_run(self) -> None:
        old_image = Image_module.new("RGB", (10, 10), (255, 0, 0))
        old_hash = ImageHash("old.png")
        old_image.save(self.cache_path / old_hash)
        twitch = _FakeTwitch(200, _png_bytes((0, 255, 0)))
        image_cache = self._make_cache(twitch)
        image_cache._hashes[URL] = {
            "hash": old_hash,
            "expires": datetime.now(timezone.utc) - timedelta(minutes=1),
            "fallback": False,
        }

        await image_cache.get(URL)

        self.assertEqual(twitch.requests, 1)
        fetched_image = Image_module.new("RGB", (10, 10), (0, 255, 0))
        self.assertEqual(image_cache._hashes[URL]["hash"], image_cache._hash(fetched_image))
        remaining = image_cache._hashes[URL]["expires"] - datetime.now(timezone.utc)
        self.assertGreater(remaining, timedelta(days=6))

    async def test_fallback_uses_short_lifetime_and_hit_does_not_extend(self) -> None:
        twitch = _FakeTwitch(404)
        image_cache = self._make_cache(twitch)

        await image_cache.get(URL)

        self.assertEqual(twitch.requests, 1)
        entry = image_cache._hashes[URL]
        self.assertTrue(entry["fallback"])
        self._assert_fallback_lifetime(entry)

        pinned_expires = datetime.now(timezone.utc) + timedelta(minutes=5)
        entry["expires"] = pinned_expires
        await image_cache.get(URL)

        self.assertEqual(twitch.requests, 1)
        self.assertEqual(entry["expires"], pinned_expires)

    def _assert_fallback_lifetime(self, entry: cache.ExpiringHash) -> None:
        remaining = entry["expires"] - datetime.now(timezone.utc)
        self.assertGreater(remaining, timedelta(minutes=55))
        self.assertLessEqual(remaining, timedelta(hours=1))

    async def test_concurrent_fetch_keeps_lock_until_waiter_finishes(self) -> None:
        image_cache = self._make_cache(_FakeTwitch(404))
        first_gate = asyncio.Event()
        calls = 0
        active = 0
        max_active = 0

        async def fake_fetch(url: URLType):
            nonlocal calls, active, max_active
            calls += 1
            call_number = calls
            active += 1
            max_active = max(max_active, active)
            try:
                if call_number == 1:
                    await first_gate.wait()
                    raise RuntimeError("simulated fetch failure")
                # a waiting task must still see the original lock entry
                self.assertIn(URL, image_cache._fetch_locks)
                self.assertEqual(image_cache._fetch_locks[URL].users, 1)
                image = Image_module.new("RGB", (10, 10), (0, 0, 255))
                return image, ImageHash("success.png")
            finally:
                active -= 1

        image_cache._fetch = fake_fetch  # type: ignore[method-assign]
        first_task = asyncio.create_task(image_cache.get(URL))
        while calls < 1:
            await asyncio.sleep(0)
        second_task = asyncio.create_task(image_cache.get(URL))
        while URL not in image_cache._fetch_locks or image_cache._fetch_locks[URL].users < 2:
            await asyncio.sleep(0)

        first_gate.set()
        with self.assertRaises(RuntimeError):
            await first_task
        await second_task

        self.assertEqual(image_cache._fetch_locks, {})
        self.assertEqual(calls, 2)
        self.assertEqual(max_active, 1)


if __name__ == "__main__":
    unittest.main()
