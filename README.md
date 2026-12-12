# MrDon Music — bot nhạc Discord

Bot Python dùng slash command để tìm và phát **từng bài**, có hàng đợi riêng cho mỗi server. Bot tự kết nối kênh thoại của người dùng khi nhận `/play`.

## Nguồn nhạc và giới hạn thực tế

- Nhập tên bài/nghệ sĩ: bot tìm trên YouTube qua yt-dlp.
- Nhập liên kết bài hát: thử phát từ các trang và URL âm thanh công khai mà [yt-dlp hỗ trợ](https://github.com/yt-dlp/yt-dlp/blob/master/supportedsites.md). YouTube, SoundCloud và Bandcamp là các ví dụ, nhưng tính khả dụng phụ thuộc từng bài, khu vực, thay đổi của nền tảng và yt-dlp. Không phải mọi đường dẫn đều phát được.
- Liên kết **một bài Spotify**: đọc tên qua Spotify oEmbed, rồi tìm bản phù hợp trên YouTube. **Không phát âm thanh trực tiếp từ Spotify**; kết quả tìm kiếm có thể là bản khác.
- Liên kết **một bài Apple Music** có tham số `?i=...`: đọc metadata qua iTunes Lookup rồi tìm trên YouTube. **Không phát trực tiếp Apple Music**; kết quả có thể khác. Một số liên kết hoặc quốc gia có thể không trả metadata.
- Không hỗ trợ đưa cả playlist/album vào hàng đợi, nhạc cần đăng nhập hoặc vượt DRM, và không cam kết hỗ trợ tất cả nền tảng. Nếu link Spotify/Apple Music không đọc được, hãy tìm bằng tên bài + nghệ sĩ.
- Bot cần Internet, FFmpeg và phải được chạy liên tục; tắt máy/chương trình thì bot ngừng hoạt động. Bot không tự rời kênh khi hết bài; dùng `/leave`.

## 1. Tạo bot và mời vào server

1. Vào <https://discord.com/developers/applications>, đăng nhập, chọn **New Application** và đặt tên.
2. Mở mục **Bot**, tạo/reset token và sao chép token. Token là mật khẩu của bot: không gửi cho người khác, không đăng công khai hoặc commit vào Git. Nếu lộ, reset token ngay.
3. Trong **OAuth2 → URL Generator**, chọn scopes `bot` và `applications.commands`. Trong Bot Permissions, chọn **View Channels**, **Send Messages**, **Connect**, **Speak**. Nếu server giới hạn quyền theo kênh, cấp quyền tương ứng trong kênh văn bản và thoại. Không cần Administrator.
4. Mở URL được tạo, chọn server bạn có quyền quản lý và xác nhận mời bot.
5. **Bật Message Content Intent** (bắt buộc từ khi có lệnh tiền tố `p!`): vào mục **Bot → Privileged Gateway Intents**, bật công tắc **Message Content Intent** rồi Save. Thiếu bước này bot sẽ không khởi động được và log báo `PrivilegedIntentsRequired`.

## 2. Cài và chạy trên Windows (PowerShell)

Cài [Python 3.10 trở lên](https://www.python.org/downloads/) và đánh dấu **Add Python to PATH**. Cài [FFmpeg](https://ffmpeg.org/download.html), bảo đảm lệnh `ffmpeg -version` chạy được trong PowerShell. Nếu có Windows Package Manager, bạn có thể dùng `winget install Gyan.FFmpeg`, sau đó mở PowerShell mới.

Giải nén tệp, mở PowerShell tại thư mục `mrdon-music` (thư mục chứa `bot.py`), rồi chạy:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
notepad .env
```

Trong Notepad, thay `your_bot_token_here` bằng token bot, lưu rồi đóng. Không xóa `DISCORD_TOKEN=`. Chạy:

```powershell
.\.venv\Scripts\python.exe bot.py
```

Để dừng, nhấn **Ctrl+C**. Những lần sau chỉ cần mở PowerShell tại thư mục này và chạy lại lệnh cuối.

## 3. Cài và chạy trên Linux/VPS

Ví dụ Ubuntu/Debian:

```bash
sudo apt update
sudo apt install -y python3 python3-venv ffmpeg
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env
nano .env
# Điền DISCORD_TOKEN, lưu tệp và thoát nano.
.venv/bin/python bot.py
```

Nếu muốn chạy liên tục trên VPS, cần thiết lập quản lý tiến trình như systemd sau khi kiểm tra bot hoạt động. Không chạy bot bằng tài khoản root.

## 4. Chạy trên Botkeep (hosting miễn phí)

Botkeep (botkeep.cloud) có gói free phù hợp cho 1 bot nhạc nhỏ: 512 MB RAM, 50% CPU, 1 GB dung lượng, không ngủ theo lịch, không phải gia hạn thủ công. Đã thêm sẵn `main.py` để chạy đúng chuẩn của họ.

Các bước:

1. Đăng ký tại `https://botkeep.cloud`, vào panel tạo server, chọn runtime **Python**.
2. Deploy bằng ZIP (tệp `mrdon-music.zip` không chứa token nên upload được an toàn) hoặc repo GitHub.
3. Start command: `python main.py`.
4. Trong mục **Environment** của panel, thêm secret `DISCORD_TOKEN` với giá trị là token bot. **Không** đặt token trong code hay trong file nào upload lên.
5. Mở Console của server trên Botkeep chạy `ffmpeg -version` để kiểm tra ảnh FFmpeg có sẵn không.
   - Nếu **có**: xong, start server.
   - Nếu **không có** (Botkeep không cho `apt` cài đặt): tải bản FFmpeg **tĩnh** cho Linux amd64 (ví dụ từ `https://www.johnvansickle.com/ffmpeg/`), lấy file thực thi `ffmpeg` đặt vào thư mục `bin/` cạnh `bot.py` rồi deploy lại. Bot đã được viết để tự nhận `bin/ffmpeg` và thêm vào PATH.
6. Sau khi start, xem Console log; nếu thấy `Logged in as ...` là bot đã online, gõ `/play` trong Discord để thử.

Lưu ý khi chạy trên hosting cloud:

- yt-dlp chạy từ IP datacenter nên YouTube đôi khi trả lỗi "Sign in to confirm you're not a bot" hoặc chặn stream. Nếu gặp, nâng cấp yt-dlp lên bản mới nhất; bản free RAM 512 MB đủ cho 1–2 server nhạc, không đủ cho nhiều server đông người.
- Queue nằm trong RAM: restart server là mất hàng đợi (thiết kế hiện tại vốn vậy).

## Slash command và lệnh tiền tố `p!`

Bot hỗ trợ song song 2 kiểu lệnh — dùng cách nào cũng được:

| Slash | Tiền tố | Chức năng |
|---|---|---|
| `/play query:<tên hoặc liên kết>` | `p!u <tên hoặc link>` (hoặc `p!play`, `p!p`) | Tìm và thêm một bài vào hàng đợi; tự vào kênh thoại của bạn |
| `/queue` | `p!q` | Xem bài hiện tại và tối đa 10 bài kế tiếp |
| `/skip` | `p!s` hoặc `p!next` | Bỏ qua bài hiện tại |
| `/pause` | `p!pause` | Tạm dừng |
| `/resume` | `p!r` | Tiếp tục |
| `/stop` | `p!stop` | Dừng và xóa hàng đợi, vẫn ở trong kênh |
| `/leave` | `p!dc` | Dừng, xóa hàng đợi và rời kênh |

Ví dụ: gõ trực tiếp trong kênh chat `p!u cherry wine` hoặc `p!u https://open.spotify.com/track/...` — bot bắt ngay, không cần gõ slash.

Lệnh tiền tố **không phân biệt chữ hoa/thường**: `P!U`, `p!U`, `P!u` và `P!Q`, `P!DC`… đều dùng được như nhau.

Lệnh điều khiển yêu cầu người dùng ở cùng kênh thoại với bot.

Cơ chế đa nguồn: nếu YouTube từ chối (403/429 với IP máy chủ) ở bước tìm hoặc ở bước lấy stream, bot **tự chuyển sang SoundCloud** — tìm lại theo tên bài và phát bản SoundCloud, kèm thông báo 🔁 trong kênh chat. Các bài bị YouTube chặn vì độ tuổi hoặc khu vực vẫn không phát được nếu thiếu cookie đăng nhập; đây là giới hạn của mọi bot nhạc không dùng tài khoản.

Tốc độ bắt nhạc: link hoặc tên bài chỉ cần **một lần** xử lý — bot lấy sẵn link stream ngay lúc nhận lệnh rồi phát luôn, không tra cứu lần hai. Bài đầu tiên sau khi khởi động có thể chậm hơn (bot phải giải mã hóa của YouTube một lần, kết quả được lưu cache tại `.ytdlp-cache/` và dùng lại cho các bài sau cũng như qua các lần restart). Đo tham chiếu: các bài sau bài đầu thường mất khoảng 3 giây từ lúc gõ lệnh đến lúc có tiếng, tùy tình trạng mạng tới YouTube. Bài bị lỗi cũng thất bại nhanh thay vì treo hàng chục giây (số lần thử lại đã bị giới hạn). Lệnh tiền tố đọc nội dung tin nhắn nên cần bật **Message Content Intent** trong Developer Portal (mục 1, bước 5); nếu thiếu, log khi khởi động sẽ báo `PrivilegedIntentsRequired`. Mỗi server có hàng đợi tối đa 100 bài; hàng đợi nằm trong bộ nhớ và sẽ mất khi bot khởi động lại.

## Xử lý sự cố

- **Không thấy slash command:** kiểm tra bot đã được mời với `applications.commands`; lệnh global có thể mất thời gian đồng bộ. Để thử nhanh trên một server, bật Developer Mode trong Discord, sao chép Server ID, thêm `DISCORD_GUILD_ID=<ID>` vào `.env` rồi khởi động lại. Cách này chỉ đồng bộ lệnh tới server đó trong chế độ thử nghiệm.
- **Bot không vào/phát được:** kiểm tra FFmpeg (`ffmpeg -version`), các quyền View Channel, Connect, Speak và quyền ghi đè tại kênh. Bot này dành cho kênh thoại thông thường, không xử lý luồng yêu cầu phát biểu riêng của Stage Channel.
- **Một số link không phát:** nền tảng có thể yêu cầu đăng nhập, chặn trung tâm dữ liệu, giới hạn khu vực, thay đổi giao diện hoặc từ chối truy cập. Cập nhật bằng `.venv\\Scripts\\python.exe -m pip install -U "yt-dlp[default]"` trên Windows hoặc `.venv/bin/python -m pip install -U "yt-dlp[default]"` trên Linux; thử bài/link khác. Xem log trong cửa sổ chạy bot.
- **YouTube trả 403 Forbidden trong Console khi phát:** yt-dlp lấy được stream nhưng ffmpeg mở link thì bị từ chối — đặc trưng khi bot chạy từ IP datacenter. Bot đã đối phó sẵn: `yt-dlp[default]` + deno để giải challenge JavaScript, ép player client an toàn (`visionos,tv_simply,ios,android_vr,mweb` — đổi bằng biến môi trường `YTDLP_PLAYER_CLIENTS`) và tự thử lại qua nguồn dự phòng khi 403. Nếu vẫn lỗi thường xuyên, đổi danh sách client (ví dụ `tv_samsung,visionos,ios`) và nâng yt-dlp lên bản mới nhất.
- **Bot phát nhưng không ai nghe thấy (vòng nói xanh vẫn sáng):** do `davey 0.2.x` đổi API mã hóa DAVE mà `discord.py 2.7.1` chưa hỗ trợ — âm thanh bị Discord bên nhận bỏ hết. `requirements.txt` đã ghim `davey>=0.1.7,<0.2`; cài lại môi trường (`pip install -r requirements.txt`) rồi khởi động lại bot. Bot cũng tự cảnh báo trong log khi khởi động nếu thấy cặp bản không tương thích này.
- **Bot báo token không hợp lệ:** kiểm tra `.env`, không thêm dấu cách trong token; reset token nếu cần.

## An toàn triển khai

Bot tiếp nhận URL và dùng yt-dlp/FFmpeg truy cập mạng. **Chỉ dùng trong server Discord với người dùng đáng tin cậy**; mã này chưa có cơ chế chống SSRF/kiểm soát URL đầy đủ. Không công khai cho người lạ khi chạy trên mạng chứa dịch vụ nội bộ hoặc thông tin nhạy cảm. Với triển khai công khai, cần cơ chế cô lập mạng và kiểm soát truy cập phù hợp. Không đưa token vào mã nguồn.

## Kiểm thử

```bash
python -m unittest discover -s tests -v
```

Các kiểm thử đi kèm dùng mock, không thay thế kiểm thử Discord, FFmpeg và nguồn nhạc thực tế bằng token của bạn.
