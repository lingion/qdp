"""FLAC 封面嵌入路径的回归锁。

审计发现: _embed_flac_img 用了不存在的 os.getsize(应为 os.path.getsize),
AttributeError 不在 (OSError, ValueError, TypeError) 捕获范围内, 穿透到
tag_flac 的外层 except Exception 被吞成一条 error 日志 —— 结果是只要
目录里有封面且开启 embed_art, 整份 FLAC 标签(标题/艺人/专辑)全部静默丢失。
"""
import os
import tempfile
import unittest

from mutagen.flac import FLAC

from qdp.metadata import tag_flac
from tests.test_library_tools import _make_min_flac, _album_meta


class FlacCoverEmbedTests(unittest.TestCase):
    def test_tag_flac_with_cover_embeds_picture_and_keeps_tags(self):
        with tempfile.TemporaryDirectory() as tmp:
            audio_path = os.path.join(tmp, "track.flac")
            _make_min_flac(audio_path, title="Old", artist="Old")
            cover_path = os.path.join(tmp, "cover.jpg")
            with open(cover_path, "wb") as fp:
                fp.write(b"\xff\xd8\xff\xe0" + b"\x00" * 64 + b"\xff\xd9")

            track = {
                "title": "New Title",
                "track_number": 3,
                "media_number": 1,
                "performer": {"name": "Performer"},
            }
            album = _album_meta()
            tag_flac(audio_path, tmp, audio_path, track, album, istrack=False, em_image=True)

            parsed = FLAC(audio_path)
            self.assertEqual(parsed["TITLE"], ["New Title"], "封面存在时标签写入不得被中断")
            self.assertEqual(parsed["ALBUM"], ["Album"])
            self.assertEqual(len(parsed.pictures), 1, "封面应被嵌入")

    def test_tag_flac_without_cover_still_writes_tags(self):
        with tempfile.TemporaryDirectory() as tmp:
            audio_path = os.path.join(tmp, "track.flac")
            _make_min_flac(audio_path)
            track = {"title": "Solo", "track_number": 1, "media_number": 1}
            tag_flac(audio_path, tmp, audio_path, track, _album_meta(), istrack=False, em_image=True)
            parsed = FLAC(audio_path)
            self.assertEqual(parsed["TITLE"], ["Solo"])
            self.assertEqual(len(parsed.pictures), 0)


if __name__ == "__main__":
    unittest.main()