"""Discord music bot. Python 3.10+ and FFmpeg are required."""
from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import dataclass, field
import json
import logging
import os
import re
import shutil
import sysconfig
import time
from urllib.parse import parse_qs, urlencode, urlparse
from urllib.request import Request, urlopen

import discord
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv
import yt_dlp

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("music")
MAX_QUEUE = 100
MAX_INPUT = 1000
CACHE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".ytdlp-cache")
os.makedirs(CACHE_DIR, exist_ok=True)
YDL_OPTIONS = {
    "format": "bestaudio/best", "noplaylist": True, "quiet": True,
    "no_warnings": True, "default_search": "ytsearch1",
    "ignoreconfig": True, "skip_download": True,
    # That bai nhanh thay vi keo dai: yt-dlp mac dinh thu 10 lan/URL.
    "retries": 2, "fragment_retries": 2, "socket_timeout": 15,
    # Cache ket qua giai challenge nsig -> cac lan extract sau nhanh hon nhieu.
    "cachedir": CACHE_DIR,
}
# Link stream YouTube (googlevideo) con han sau khi lay; tai lai khi qua han.
STREAM_URL_TTL_SECONDS = 600
# YouTube 403 Forbidden khi ffmpeg mở stream lấy bằng player client bị siết
# (đo được trên máy chủ datacenter 11/2026). Override bằng env YTDLP_PLAYER_CLIENTS.
DEFAULT_PLAYER_CLIENTS = "visionos,tv_simply,ios,android_vr,mweb"
_player_clients = [c.strip().lower() for c in os.getenv("YTDLP_PLAYER_CLIENTS", DEFAULT_PLAYER_CLIENTS).split(",") if c.strip()] or DEFAULT_PLAYER_CLIENTS.split(",")
_retry_clients = _player_clients[len(_player_clients) // 2:] + _player_clients[:len(_player_clients) // 2]
FFMPEG_OPTIONS = {
    "before_options": "-nostdin -reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5",
    "options": "-vn",
}

@dataclass
class Track:
    title: str
    url: str
    requester: str
    stream_url: str | None = None  # link stream lay san luc tim de phat ngay
    stream_at: float = 0.0  # thoi diem lay, het han sau STREAM_URL_TTL_SECONDS

@dataclass
class GuildState:
    queue: deque[Track] = field(default_factory=deque)
    current: Track | None = None
    worker: asyncio.Task | None = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    channel: discord.abc.Messageable | None = None

states: dict[int, GuildState] = {}
extraction_limit = asyncio.Semaphore(4)


def state_for(guild_id: int) -> GuildState:
    return states.setdefault(guild_id, GuildState())


def get_json(url: str) -> dict:
    req = Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; MrDonMusicBot/1.0)"})
    with urlopen(req, timeout=12) as response:
        return json.loads(response.read(1024 * 1024))


def normalize_query(query: str) -> str:
    """Map supported catalog track links to a text search; reject other catalog URLs."""
    parsed = urlparse(query)
    host = (parsed.hostname or "").lower()
    if host in {"open.spotify.com", "www.open.spotify.com"}:
        if not re.fullmatch(r"/track/[A-Za-z0-9]+/?", parsed.path):
            raise ValueError("Spotify: hiện chỉ hỗ trợ liên kết một bài hát, không hỗ trợ playlist hoặc album.")
        data = get_json("https://open.spotify.com/oembed?" + urlencode({"url": query}))
        title = data.get("title")
        if not title:
            raise ValueError("Không đọc được thông tin bài Spotify; hãy tìm bằng tên bài và nghệ sĩ.")
        return f"{title} audio"
    if host == "music.apple.com":
        track_id = parse_qs(parsed.query).get("i", [None])[0]
        if not track_id or not track_id.isdigit():
            raise ValueError("Apple Music: cần liên kết đến một bài hát có tham số i; chưa hỗ trợ playlist hoặc album.")
        data = get_json("https://itunes.apple.com/lookup?" + urlencode({"id": track_id}))
        results = data.get("results") or []
        if not results or not results[0].get("trackName"):
            raise ValueError("Không đọc được bài Apple Music; hãy tìm bằng tên bài và nghệ sĩ.")
        return f"{results[0]['trackName']} {results[0].get('artistName', '')} audio"
    return query


def _is_youtube_url(url: str) -> bool:
    host = (urlparse(url).netloc or "").lower()
    return host == "youtu.be" or host.endswith("youtube.com")


def _extract_one(search: str, requester: str) -> Track:
    with yt_dlp.YoutubeDL(YDL_OPTIONS) as ydl:
        info = ydl.extract_info(search, download=False)
    if info and "entries" in info:
        info = next((item for item in info["entries"] if item), None)
    if not info:
        raise ValueError("Không tìm thấy bài hát.")
    url = info.get("webpage_url") or info.get("original_url") or info.get("url")
    if not url or urlparse(url).scheme not in {"http", "https"}:
        raise ValueError("Không tìm được liên kết phát hợp lệ.")
    track = Track(str(info.get("title") or "Không rõ tên")[:200], url, requester)
    stream_url = info.get("url")
    if stream_url and urlparse(str(stream_url)).scheme in {"http", "https"}:
        # Da co san link stream trong ket qua tim -> phat ngay, bo qua lan extract thu hai.
        track.stream_url, track.stream_at = str(stream_url), time.time()
    return track


def extract_sc_track(title: str, requester: str) -> Track:
    """Tìm bài trên SoundCloud theo tên — nguồn dự phòng khi YouTube chặn IP máy chủ."""
    return _extract_one("scsearch1:" + title.strip()[:200], requester)


def extract_track(query: str, requester: str) -> Track:
    query = query.strip()
    if not query or len(query) > MAX_INPUT:
        raise ValueError(f"Hãy nhập tên hoặc liên kết dài từ 1 đến {MAX_INPUT} ký tự.")
    parsed = urlparse(query)
    if parsed.scheme and parsed.scheme not in {"http", "https"}:
        raise ValueError("Chỉ chấp nhận tên bài hát hoặc liên kết HTTP/HTTPS.")
    query = normalize_query(query)
    is_url = bool(parsed.scheme)
    if is_url:
        prefixes = [""]  # truy van truc tiep theo URL
    else:
        prefixes = ["ytsearch1:", "scsearch1:"]  # ten bai: YouTube truoc, SoundCloud du phong
    last_error: Exception | None = None
    for prefix in prefixes:
        try:
            return _extract_one(prefix + query, requester)
        except (yt_dlp.utils.DownloadError, ValueError) as exc:
            last_error = exc
            if prefix == "ytsearch1:":
                log.warning("YouTube thất bại (%s), thử SoundCloud…", str(exc)[:120])
    raise last_error or ValueError("Không tìm thấy bài hát.")


def extract_stream(url: str, client_order: list[str] | None = None) -> str:
    opts = dict(YDL_OPTIONS)
    opts["extractor_args"] = {"youtube": {"player_client": client_order or _player_clients}}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
    if info and "entries" in info:
        info = next((item for item in info["entries"] if item), None)
    stream = (info or {}).get("url")
    if not stream or urlparse(stream).scheme not in {"http", "https"}:
        raise ValueError("Không lấy được luồng âm thanh HTTP/HTTPS.")
    return stream


async def run_extractor(func, *args):
    async with extraction_limit:
        return await asyncio.to_thread(func, *args)


async def notify(channel, message: str):
    if channel:
        try:
            await channel.send(message, allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException:
            log.warning("Could not send status message", exc_info=True)


async def player_loop(guild: discord.Guild, state: GuildState):
    try:
        while True:
            async with state.lock:
                voice = guild.voice_client
                if not voice or not voice.is_connected() or not state.queue:
                    state.current = None
                    return
                track = state.queue.popleft()
                state.current = track
                channel = state.channel
            try:
                last_extraction_error: Exception | None = None
                plans: list[tuple[str, list[str] | None]] = [
                    ("yt", _player_clients),
                    ("yt-retry", _retry_clients),
                    ("soundcloud", _player_clients),
                ]
                played = False
                for attempt, (label, order) in enumerate(plans):
                    if label == "soundcloud":
                        # YouTube tu choi het nguon stream -> cuu bai bang SoundCloud theo ten.
                        if not _is_youtube_url(track.url) or not track.title:
                            continue
                        try:
                            rescued = await run_extractor(extract_sc_track, track.title, track.requester)
                            stream = rescued.stream_url or await run_extractor(extract_stream, rescued.url, order)
                            track.stream_url, track.stream_at = stream, time.time()
                        except asyncio.CancelledError:
                            raise
                        except Exception as exc:
                            last_extraction_error = last_extraction_error or exc
                            log.warning("SoundCloud rescue failed for %r", track.title[:80])
                            continue
                        await notify(channel, "🔁 YouTube từ chối nguồn này — phát bản SoundCloud thay thế.")
                    elif label == "yt" and track.stream_url and time.time() - track.stream_at < STREAM_URL_TTL_SECONDS:
                        stream = track.stream_url
                    else:
                        try:
                            stream = await run_extractor(extract_stream, track.url, order)
                            track.stream_url, track.stream_at = stream, time.time()
                        except asyncio.CancelledError:
                            raise
                        except Exception as exc:
                            last_extraction_error = exc
                            log.warning("Extraction failed with clients %s", ",".join(order), exc_info=True)
                            continue
                    # A stop/disconnect may have happened while the extractor ran.
                    async with state.lock:
                        if state.current is not track or guild.voice_client is not voice or not voice.is_connected():
                            break
                        source = discord.FFmpegPCMAudio(stream, **FFMPEG_OPTIONS)
                        done = asyncio.get_running_loop().create_future()
                        loop = asyncio.get_running_loop()
                        def after(err):
                            def complete():
                                if not done.done():
                                    done.set_result(err)
                            loop.call_soon_threadsafe(complete)
                        try:
                            voice.play(source, after=after)
                        except Exception:
                            source.cleanup()
                            raise
                    await notify(channel, f"🎵 Đang phát: **{discord.utils.escape_markdown(track.title)}** · yêu cầu bởi {track.requester}")
                    error = await done
                    if not error:
                        played = True
                        break
                    log.error("Voice playback error: %s", error)
                    if attempt < len(plans) - 1:
                        await notify(channel, "⚠️ Nguồn stream bị từ chối (thường do YouTube 403). Thử nguồn dự phòng…")
                    else:
                        await notify(channel, "⚠️ Không thể phát bài này; chuyển sang bài tiếp theo.")
                if not played and last_extraction_error:
                    raise last_extraction_error
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("Failed to play track")
                await notify(channel, f"⚠️ Không thể phát **{discord.utils.escape_markdown(track.title)}**; chuyển sang bài tiếp theo.")
            finally:
                async with state.lock:
                    if state.current is track:
                        state.current = None
    finally:
        # Prevent an enqueue at the end of the worker from being stranded.
        async with state.lock:
            if state.worker is asyncio.current_task():
                state.worker = None
                if state.queue and guild.voice_client and guild.voice_client.is_connected():
                    state.worker = asyncio.create_task(player_loop(guild, state))


intents = discord.Intents.default()
# Bat buoc de doc lenh tien to "p!": can cung bat Message Content Intent
# trong Discord Developer Portal -> Bot -> Privileged Gateway Intents.
intents.message_content = True
bot = commands.Bot(command_prefix=commands.when_mentioned_or("p!", "P!"), intents=intents, case_insensitive=True)

@bot.event
async def on_ready():
    log.info("Logged in as %s (%s)", bot.user, bot.user.id)
    log.info("Lệnh tiền tố: p! — ví dụ: p!u <tên bài hoặc link>")

@bot.event
async def setup_hook():
    # Optional guild sync is fast for development; otherwise global sync can take time.
    guild_id = os.getenv("DISCORD_GUILD_ID", "").strip()
    if guild_id:
        guild = discord.Object(id=int(guild_id))
        bot.tree.copy_global_to(guild=guild)
        await bot.tree.sync(guild=guild)
        log.info("Commands synced to guild %s", guild_id)
    else:
        await bot.tree.sync()
        log.info("Global commands synced")


def member_voice_channel(member):
    if not isinstance(member, discord.Member):
        return None
    return member.voice.channel if member.voice else None


def voice_check_guild(guild: discord.Guild, member) -> str | None:
    channel = member_voice_channel(member)
    if not channel:
        return "Bạn cần vào một kênh thoại trước."
    voice = guild.voice_client
    if voice and voice.is_connected() and voice.channel != channel:
        return "Bạn cần ở cùng kênh thoại với bot."
    return None


def make_reply_interaction(interaction: discord.Interaction):
    async def reply(text: str, *, ephemeral: bool = False):
        if interaction.response.is_done():
            await interaction.followup.send(text, ephemeral=ephemeral, allowed_mentions=discord.AllowedMentions.none())
        else:
            await interaction.response.send_message(text, ephemeral=ephemeral, allowed_mentions=discord.AllowedMentions.none())
    return reply


def make_reply_ctx(ctx: commands.Context):
    async def reply(text: str, *, ephemeral: bool = False):
        await ctx.reply(text, mention_author=False, allowed_mentions=discord.AllowedMentions.none())
    return reply


async def control_check_guild(guild: discord.Guild, member, reply) -> bool:
    error = voice_check_guild(guild, member)
    if not error and (not guild.voice_client or not guild.voice_client.is_connected()):
        error = "Bot chưa vào kênh thoại."
    if error:
        await reply(error, ephemeral=True)
        return False
    return True


async def play_core(guild, member, text_channel, query, reply) -> None:
    error = voice_check_guild(guild, member)
    if error:
        return await reply(error, ephemeral=True)
    state = state_for(guild.id)
    try:
        track = await run_extractor(extract_track, query, member.display_name[:80])
        async with state.lock:
            error = voice_check_guild(guild, member)
            if error:
                return await reply(error, ephemeral=True)
            if len(state.queue) >= MAX_QUEUE:
                return await reply("Hàng đợi đã đầy (tối đa 100 bài).", ephemeral=True)
            voice = guild.voice_client
            if not voice or not voice.is_connected():
                voice = await member_voice_channel(member).connect(timeout=20)
            state.channel = text_channel
            state.queue.append(track)
            position = len(state.queue)
            if not state.worker or state.worker.done():
                state.worker = asyncio.create_task(player_loop(guild, state))
        await reply(f"✅ Đã thêm **{discord.utils.escape_markdown(track.title)}** vào hàng đợi (vị trí {position}).")
    except ValueError as exc:
        await reply(str(exc)[:300], ephemeral=True)
    except yt_dlp.utils.DownloadError as exc:
        log.warning("Extraction failed: %s", exc)
        await reply("Không tìm hoặc đọc được bài này. Hãy thử tên bài khác hoặc kiểm tra liên kết.", ephemeral=True)
    except Exception:
        log.exception("Play command failed")
        await reply("Không thể thêm bài. Hãy kiểm tra quyền kênh thoại, FFmpeg và nhật ký bot.", ephemeral=True)


async def skip_core(guild, member, reply) -> None:
    if not await control_check_guild(guild, member, reply): return
    state = state_for(guild.id)
    async with state.lock:
        voice = guild.voice_client
        if not state.current:
            return await reply("Không có bài nào đang phát.", ephemeral=True)
        if voice.is_playing() or voice.is_paused():
            voice.stop()
        else:
            # Cancel the pending extraction result for the current track.
            state.current = None
    await reply("⏭️ Đã bỏ qua bài hiện tại.")


async def pause_core(guild, member, reply) -> None:
    if not await control_check_guild(guild, member, reply): return
    voice = guild.voice_client
    if not voice.is_playing():
        return await reply("Không có bài nào đang phát.", ephemeral=True)
    voice.pause()
    await reply("⏸️ Đã tạm dừng.")


async def resume_core(guild, member, reply) -> None:
    if not await control_check_guild(guild, member, reply): return
    voice = guild.voice_client
    if not voice.is_paused():
        return await reply("Không có bài nào đang tạm dừng.", ephemeral=True)
    voice.resume()
    await reply("▶️ Đã tiếp tục.")


async def queue_core(guild, reply) -> None:
    state = state_for(guild.id)
    async with state.lock:
        current = state.current
        tracks = list(state.queue)
    lines = [f"**Đang phát:** {discord.utils.escape_markdown(current.title)}" if current else "**Đang phát:** không có"]
    lines += [f"{i}. {discord.utils.escape_markdown(t.title[:120])}" for i, t in enumerate(tracks[:10], 1)]
    if len(tracks) > 10: lines.append(f"… và {len(tracks)-10} bài khác.")
    await reply("\n".join(lines))


async def stop_core(guild, member, reply) -> None:
    if not await control_check_guild(guild, member, reply): return
    state = state_for(guild.id)
    async with state.lock:
        state.queue.clear()
        state.current = None
        voice = guild.voice_client
        if voice.is_playing() or voice.is_paused():
            voice.stop()
    await reply("⏹️ Đã dừng nhạc và xóa hàng đợi.")


async def leave_core(guild, member, reply) -> None:
    if not await control_check_guild(guild, member, reply): return
    state = state_for(guild.id)
    async with state.lock:
        state.queue.clear()
        state.current = None
        voice = guild.voice_client
        if voice:
            if voice.is_playing() or voice.is_paused():
                voice.stop()
            await voice.disconnect(force=True)
    await reply("👋 Đã rời kênh thoại.")


# ----- Slash commands (/play, /skip, ...) -----

@bot.tree.command(name="play", description="Phát hoặc thêm một bài vào hàng đợi")
@app_commands.describe(query="Tên bài hát hoặc liên kết đến một bài hát")
async def play(interaction: discord.Interaction, query: str):
    if not interaction.guild:
        return await interaction.response.send_message("Lệnh này chỉ dùng trong máy chủ.", ephemeral=True)
    error = voice_check_guild(interaction.guild, interaction.user)
    if error:
        return await interaction.response.send_message(error, ephemeral=True)
    await interaction.response.defer(thinking=True)
    await play_core(interaction.guild, interaction.user, interaction.channel, query, make_reply_interaction(interaction))

@bot.tree.command(name="skip", description="Bỏ qua bài đang phát")
async def skip(interaction: discord.Interaction):
    if not interaction.guild:
        return await interaction.response.send_message("Lệnh này chỉ dùng trong máy chủ.", ephemeral=True)
    await skip_core(interaction.guild, interaction.user, make_reply_interaction(interaction))

@bot.tree.command(name="pause", description="Tạm dừng bài đang phát")
async def pause(interaction: discord.Interaction):
    if not interaction.guild:
        return await interaction.response.send_message("Lệnh này chỉ dùng trong máy chủ.", ephemeral=True)
    await pause_core(interaction.guild, interaction.user, make_reply_interaction(interaction))

@bot.tree.command(name="resume", description="Tiếp tục bài đã tạm dừng")
async def resume(interaction: discord.Interaction):
    if not interaction.guild:
        return await interaction.response.send_message("Lệnh này chỉ dùng trong máy chủ.", ephemeral=True)
    await resume_core(interaction.guild, interaction.user, make_reply_interaction(interaction))

@bot.tree.command(name="queue", description="Xem hàng đợi")
async def queue(interaction: discord.Interaction):
    if not interaction.guild:
        return await interaction.response.send_message("Lệnh này chỉ dùng trong máy chủ.", ephemeral=True)
    await queue_core(interaction.guild, make_reply_interaction(interaction))

@bot.tree.command(name="stop", description="Dừng nhạc và xóa hàng đợi")
async def stop(interaction: discord.Interaction):
    if not interaction.guild:
        return await interaction.response.send_message("Lệnh này chỉ dùng trong máy chủ.", ephemeral=True)
    await stop_core(interaction.guild, interaction.user, make_reply_interaction(interaction))

@bot.tree.command(name="leave", description="Dừng nhạc và rời kênh thoại")
async def leave(interaction: discord.Interaction):
    if not interaction.guild:
        return await interaction.response.send_message("Lệnh này chỉ dùng trong máy chủ.", ephemeral=True)
    await interaction.response.defer(thinking=True)
    await leave_core(interaction.guild, interaction.user, make_reply_interaction(interaction))


# ----- Prefix commands (p!u <tên/link>, p!skip, ...) -----

def ensure_guild_ctx(ctx: commands.Context) -> bool:
    if ctx.guild:
        return True
    ctx.bot.loop.create_task(ctx.reply("Lệnh này chỉ dùng trong máy chủ."))
    return False


@bot.command(name="play", aliases=["u", "p"])
async def play_text(ctx: commands.Context, *, query: str = ""):
    if not ensure_guild_ctx(ctx): return
    query = query.strip()
    if not query:
        return await ctx.reply("Cú pháp: `p!u <tên bài hát hoặc link>`")
    ack = await ctx.reply(f"⏳ Đang bắt: {query[:120]}", mention_author=False, allowed_mentions=discord.AllowedMentions.none())
    async def reply(text: str, *, ephemeral: bool = False):
        try:
            await ack.edit(content=text)
            return
        except discord.HTTPException:
            pass
        await ctx.reply(text, mention_author=False, allowed_mentions=discord.AllowedMentions.none())
    await play_core(ctx.guild, ctx.author, ctx.channel, query, reply)

@bot.command(name="skip", aliases=["s", "next"])
async def skip_text(ctx: commands.Context):
    if not ensure_guild_ctx(ctx): return
    await skip_core(ctx.guild, ctx.author, make_reply_ctx(ctx))

@bot.command(name="pause")
async def pause_text(ctx: commands.Context):
    if not ensure_guild_ctx(ctx): return
    await pause_core(ctx.guild, ctx.author, make_reply_ctx(ctx))

@bot.command(name="resume", aliases=["r"])
async def resume_text(ctx: commands.Context):
    if not ensure_guild_ctx(ctx): return
    await resume_core(ctx.guild, ctx.author, make_reply_ctx(ctx))

@bot.command(name="queue", aliases=["q"])
async def queue_text(ctx: commands.Context):
    if not ensure_guild_ctx(ctx): return
    await queue_core(ctx.guild, make_reply_ctx(ctx))

@bot.command(name="stop")
async def stop_text(ctx: commands.Context):
    if not ensure_guild_ctx(ctx): return
    await stop_core(ctx.guild, ctx.author, make_reply_ctx(ctx))

@bot.command(name="leave", aliases=["dc"])
async def leave_text(ctx: commands.Context):
    if not ensure_guild_ctx(ctx): return
    await leave_core(ctx.guild, ctx.author, make_reply_ctx(ctx))


def _ensure_ffmpeg_path() -> None:
    """Dùng ffmpeg tĩnh đặt tại bin/ffmpeg nếu máy chủ không có ffmpeg trong PATH."""
    if shutil.which("ffmpeg"):
        return
    local_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bin")
    if os.path.isfile(os.path.join(local_dir, "ffmpeg")):
        os.environ["PATH"] = local_dir + os.pathsep + os.environ.get("PATH", "")


def _ensure_js_runtime() -> None:
    """yt-dlp (PyPI) cần deno trên PATH để giải challenge JavaScript của YouTube."""
    if shutil.which("deno"):
        return
    import site
    candidates = []
    try:
        candidates.append(os.path.join(site.getuserbase(), "bin"))
    except Exception:
        pass
    candidates.append(sysconfig.get_path("scripts") or "")
    for d in candidates:
        if d and os.path.isfile(os.path.join(d, "deno")):
            os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")
            return


def _parse_version(v: str) -> tuple[int, ...]:
    parts: list[int] = []
    for piece in v.split("."):
        if not piece.isdigit():
            break
        parts.append(int(piece))
    return tuple(parts) or (0,)


def _warn_davey_mismatch() -> None:
    """davey 0.2.x đổi API mã hóa DAVE mà discord.py <2.8 chưa hỗ trợ:
    bot phát nhưng người nghe không nghe thấy gì."""
    try:
        from importlib.metadata import version
        davey_v = version("davey")
    except Exception:
        return
    if _parse_version(davey_v) >= (0, 2) and _parse_version(discord.__version__) < (2, 8):
        log.warning(
            "davey %s không tương thích discord.py %s — bot sẽ phát mà không ai nghe thấy. "
            "Giữ 'davey<0.2' trong requirements.txt.",
            davey_v, discord.__version__,
        )


def main():
    token = os.getenv("DISCORD_TOKEN", "").strip()
    if not token:
        raise SystemExit("Thiếu DISCORD_TOKEN. Hãy tạo tệp .env theo .env.example.")
    _ensure_ffmpeg_path()
    if not shutil.which("ffmpeg"):
        raise SystemExit(
            "Không tìm thấy ffmpeg trong PATH. Hãy cài FFmpeg, "
            "hoặc đặt bản ffmpeg tĩnh vào thư mục bin/ cạnh bot.py."
        )
    _ensure_js_runtime()
    if shutil.which("deno"):
        log.info("JS runtime cho yt-dlp: deno (OK)")
    else:
        log.warning("Không thấy deno trong PATH — yt-dlp có thể bị YouTube 403/429 thường xuyên hơn.")
    log.info("YouTube player clients: %s (retry: %s)", ",".join(_player_clients), ",".join(_retry_clients))
    try:
        bot.run(token, log_handler=None)
    except discord.LoginFailure:
        raise SystemExit("Token Discord không hợp lệ. Hãy kiểm tra DISCORD_TOKEN.")

if __name__ == "__main__":
    main()
