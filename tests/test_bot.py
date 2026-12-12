import asyncio
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import bot


class QueryTests(unittest.TestCase):
    def test_spotify_track_uses_catalog_metadata(self):
        with patch.object(bot, 'get_json', return_value={'title': 'Example Artist - Example Song'}):
            result = bot.normalize_query('https://open.spotify.com/track/abc123?si=123')
        self.assertEqual(result, 'Example Artist - Example Song audio')

    def test_spotify_playlist_is_not_misrepresented_as_a_track(self):
        with self.assertRaises(ValueError):
            bot.normalize_query('https://open.spotify.com/playlist/abc123')

    def test_apple_track_maps_to_search(self):
        with patch.object(bot, 'get_json', return_value={'results': [{'trackName': 'Song', 'artistName': 'Artist'}]}):
            result = bot.normalize_query('https://music.apple.com/us/album/example/123?i=456')
        self.assertEqual(result, 'Song Artist audio')

    def test_unknown_service_passes_through(self):
        self.assertEqual(bot.normalize_query('https://soundcloud.com/user/track'), 'https://soundcloud.com/user/track')

    def test_rejects_file_scheme_and_empty_query(self):
        for query in ('file:///etc/passwd', '  '):
            with self.subTest(query=query), self.assertRaises(ValueError):
                bot.extract_track(query, 'user')

    def test_youtube_failure_falls_back_to_soundcloud_search(self):
        class FakeYDL:
            def __init__(self, opts): pass
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def extract_info(self, query, download=False):
                if query.startswith('ytsearch1:'):
                    raise bot.yt_dlp.utils.DownloadError('HTTP Error 403')
                assert query.startswith('scsearch1:')
                return {"entries": [{"title": "Song (SC)", "webpage_url": "https://soundcloud.com/a/song",
                                     "url": "https://sc-cdn.example/stream"}]}
        with patch.object(bot.yt_dlp, 'YoutubeDL', FakeYDL):
            track = bot.extract_track('some song', 'user')
        self.assertIn('soundcloud.com', track.url)
        self.assertEqual(track.stream_url, 'https://sc-cdn.example/stream')

    def test_is_youtube_url(self):
        self.assertTrue(bot._is_youtube_url('https://www.youtube.com/watch?v=1'))
        self.assertTrue(bot._is_youtube_url('https://youtu.be/abc'))
        self.assertTrue(bot._is_youtube_url('https://music.youtube.com/watch?v=abc'))
        self.assertFalse(bot._is_youtube_url('https://soundcloud.com/a/song'))

    def test_extract_track_captures_stream_url_for_instant_playback(self):
        class FakeYDL:
            def __init__(self, opts): pass
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def extract_info(self, query, download=False):
                return {"entries": [{"title": "Song", "webpage_url": "https://example.com/watch?v=1",
                                     "url": "https://cdn.example.com/stream.opus"}]}
        with patch.object(bot.yt_dlp, 'YoutubeDL', FakeYDL):
            track = bot.extract_track('some song', 'user')
        self.assertEqual(track.url, 'https://example.com/watch?v=1')
        self.assertEqual(track.stream_url, 'https://cdn.example.com/stream.opus')
        self.assertGreater(track.stream_at, 0)


class PlayerTests(unittest.IsolatedAsyncioTestCase):
    async def test_worker_plays_and_clears_track(self):
        state = bot.GuildState()
        state.queue.append(bot.Track('Song', 'https://example.com/a', 'listener'))
        state.channel = MagicMock()
        state.channel.send = AsyncMock()
        voice = MagicMock()
        voice.is_connected.return_value = True
        voice.play.side_effect = lambda source, after: after(None)
        guild = MagicMock(voice_client=voice)
        with patch.object(bot, 'run_extractor', new=AsyncMock(return_value='https://example.com/audio')), patch.object(bot.discord, 'FFmpegPCMAudio'):
            state.worker = asyncio.create_task(bot.player_loop(guild, state))
            await state.worker
        self.assertFalse(state.queue)
        self.assertIsNone(state.current)
        self.assertIsNone(state.worker)
        voice.play.assert_called_once()
        state.channel.send.assert_awaited_once()

    async def test_stop_while_extracting_does_not_play(self):
        state = bot.GuildState()
        state.queue.append(bot.Track('Song', 'https://example.com/a', 'listener'))
        started = asyncio.Event()
        resume = asyncio.Event()
        async def extract(*args):
            started.set()
            await resume.wait()
            return 'https://example.com/audio'
        voice = MagicMock()
        voice.is_connected.return_value = True
        guild = MagicMock(voice_client=voice)
        with patch.object(bot, 'run_extractor', side_effect=extract), patch.object(bot.discord, 'FFmpegPCMAudio'):
            state.worker = asyncio.create_task(bot.player_loop(guild, state))
            await started.wait()
            async with state.lock:
                state.current = None
                state.queue.clear()
            resume.set()
            await state.worker
        voice.play.assert_not_called()

if __name__ == '__main__':
    unittest.main()
