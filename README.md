# Threads → video dọc

ThreadCut Studio tạo video **1080×1920, 30 fps** từ bài Threads với giọng đọc tiếng Việt, card lộ chữ theo giọng và phụ đề. Bạn có thể làm việc trên web hoặc bằng CLI Python.

```text
URL Threads → scrape → thread.json + ảnh → render → thread.mp4 + thread.srt
```

## Dùng ThreadCut Studio trên web

Trên Windows, mở **`start-studio.cmd`**. Lần đầu, launcher cài các thư viện và Chromium cho Playwright rồi mở [ThreadCut Studio](http://127.0.0.1:8765/) trong trình duyệt mặc định. Cần cài Python 3.10 trở lên. Giữ cửa sổ terminal mở trong khi dùng Studio.

1. Dán URL Threads, chọn số bình luận và bấm **Lấy bài**. Có thể dùng **Dùng bài mẫu** để thử ngay.
2. Sửa nội dung bài viết và bình luận. Chọn giọng đọc, tốc độ và video nền từ tệp, nền mẫu, thư mục `backgrounds/` hoặc thư mục riêng trên máy. Trong **Hiệu ứng khi ảnh xuất hiện**, có thể chọn thêm thư mục âm thanh cho ảnh đính kèm.
3. Nếu muốn chèn meme, chọn **Hài**, **Cảm động**, **Suy ngẫm** hoặc **Thư mục tự chọn** trong **Meme sau bài viết**.
4. Bấm **Tạo video**. Khi dựng xong, phát thử và tải MP4 hoặc SRT. Nút **JSON** trong phần chỉnh nội dung tải dữ liệu bản chỉnh sửa.

Studio chạy tại địa chỉ loopback trên máy. Tệp và ảnh từng dự án nằm trong `output/studio/`. Threads và Edge TTS cần Internet. Nếu cần phiên đăng nhập, lưu phiên bằng lệnh `login` bên dưới vào `threads-state.json`, sau đó chọn **Dùng phiên Threads đã lưu** trong **Tùy chọn lấy bài**. Bản xem trước trước khi dựng dùng bố cục mô phỏng. Video thực sẽ thay chỗ bản mô phỏng sau khi xuất.

Sau khi cài các thư viện theo mục bên dưới, bạn cũng có thể mở Studio từ PowerShell.

```powershell
.\.venv\Scripts\python.exe -m threads_video web
```

Trên macOS hoặc Linux, chạy `.venv/bin/python -m threads_video web`. Dùng `web --port 8766` để đổi cổng hoặc `web --no-open` để tự mở địa chỉ do máy chủ in ra.

## Cài đặt

Cần Python 3.10 trở lên và Internet để mở Threads và gọi Edge TTS. `imageio-ffmpeg` cấp FFmpeg trên các nền tảng có wheel đi kèm binary. Nếu hệ thống dùng bản FFmpeg riêng, có thể trỏ `IMAGEIO_FFMPEG_EXE` đến binary có bộ mã hoá `libx264`.

Trên Windows PowerShell, chạy trong thư mục chứa README.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m playwright install chromium
```

Trên macOS hoặc Linux, dùng `.venv/bin/python` thay cho `.\.venv\Scripts\python.exe`. Trên Linux, nếu Chromium thiếu thư viện hệ thống, dùng `.venv/bin/python -m playwright install --with-deps chromium`. Card mặc định dùng Arial hoặc DejaVu Sans. Có thể truyền font riêng bằng `--font` và `--font-bold`.

## Dùng CLI

Đặt ít nhất một video trong `backgrounds/`. Thay URL bên dưới bằng URL bài đăng thật. Có thể chỉnh `output/thread.json` sau lệnh đầu tiên.

```powershell
.\.venv\Scripts\python.exe -m threads_video scrape "https://www.threads.com/@user/post/ABC123" --top 5 --json output/thread.json
.\.venv\Scripts\python.exe -m threads_video render output/thread.json --backgrounds backgrounds --output output/thread.mp4
```

Để chạy liền hai bước, dùng `run`.

```powershell
.\.venv\Scripts\python.exe -m threads_video run "https://www.threads.com/@user/post/ABC123" --top 5 --backgrounds backgrounds --output output/thread.mp4
```

Để thử renderer với nội dung tiếng Việt mẫu, dùng JSON trong `examples/`. Lệnh này vẫn cần một video nền và kết nối Edge TTS.

```powershell
.\.venv\Scripts\python.exe -m threads_video render examples/thread.json --backgrounds backgrounds --output output/demo.mp4 --voice vi-VN-NamMinhNeural --rate=-5% --seed 42
```

Nếu bài cần đăng nhập, dùng `login` để mở Chromium, đăng nhập bằng tay rồi nhấn Enter trong terminal. Tệp storage state chứa phiên đăng nhập. Giữ tệp trên máy của bạn.

```powershell
.\.venv\Scripts\python.exe -m threads_video login --storage-state threads-state.json
.\.venv\Scripts\python.exe -m threads_video scrape "https://www.threads.com/@user/post/ABC123" --storage-state threads-state.json --scrolls 20
```

## Cấu trúc

```text
threads_video/
  __main__.py       Lệnh web, scrape, render, run và login
  web.py            API cục bộ và tác vụ nền cho Studio
  studio/           Giao diện Studio và video nền mẫu
  scrape.py         Playwright, chuẩn hoá dữ liệu, xếp hạng, tải ảnh và ghi JSON
  dom.js            Bộ trích xuất dữ liệu từ giao diện Threads
  speech.py         Edge TTS, mốc từng từ và nối âm thanh theo timeline
  text.py           Chuẩn hóa riêng lời đọc và ánh xạ về văn bản gốc
  teencode.json     Từ điển phiên âm các từ viết tắt
  cards.py          Bố cục card, emoji màu, xuống dòng và độ mở rộng của thẻ
  memes.py          Chọn ảnh và hiệu ứng âm thanh theo chủ đề
  render.py        Timeline 30 fps, lặp nền, ghép video và xuất MP4/SRT
examples/
  thread.json       Dữ liệu mẫu để thử render
backgrounds/        Video nền của bạn
images/             Ảnh meme theo chủ đề
musics/             Âm thanh meme theo chủ đề
output/             JSON, thư mục ảnh, MP4 và SRT được tạo khi chạy
requirements.txt
start-studio.cmd   Launcher Windows
```

Playwright đọc bài chính và bình luận từ trang, đồng thời tận dụng dữ liệu có cấu trúc khi trình duyệt nhận được. JSON lưu `source_url`, `post`, `comments` và thông tin lần thu thập. Mỗi bài hoặc bình luận có `author`, `created_at`, `text`, `images` và `metrics`. Chỉ số thiếu có giá trị `null`. Nếu giao diện hiển thị số rút gọn như `76K`, CLI lưu `76000` và đánh dấu trường trong `metrics_approximate`.

Ảnh tải về nằm cạnh JSON. `author.avatar_path` và từng `images[].path` nhận đường dẫn tới ảnh trên máy, tính tương đối từ thư mục của JSON. Ví dụ, thêm `"images": [{"path": "photo.jpg"}]` để dùng ảnh `photo.jpg` nằm cạnh JSON. Giữ cây thư mục ảnh khi di chuyển JSON. Renderer đọc bình luận theo thứ tự trong mảng, nên có thể xoá hoặc đổi thứ tự trước khi xuất.

Lời gửi đến Edge TTS được bỏ emoji, mặt cười, dấu ngắt câu và xuống dòng. Các từ viết tắt như `ng`, `ngta`, `ko` và `k` được mở rộng theo `threads_video/teencode.json`. Khởi động lại Studio sau khi chỉnh từ điển. Bài viết và SRT dùng nguyên văn kể cả emoji, dấu câu và teencode. Card bỏ dòng `@username` và hiện giờ theo múi giờ Việt Nam.

Từ điển cũng có các cách đọc do bạn chọn, gồm `t` → **tao**, `lms` → **làm sao**, `ykr` → **ý kiến riêng**, `nt` → **nhắn tin** và `đc` → **được**. Bạn có thể sửa nghĩa của những chữ tắt theo cách nhóm mình hay dùng.

Chọn **Emma · Việt–Anh** để đọc xen kẽ hai ngôn ngữ. Emma đọc `cmt`, `fl` và `sub` thành `comment`, `follow` và `subscribe`. Với Hoài My và Nam Minh, các từ này được đọc là **com mần**, **pho lâu** và **đăng kí**, còn `crush` được đọc là **cờ rớt**. CLI dùng `--voice en-US-EmmaMultilingualNeural` để chọn Emma.

Card bài chính hiện đầy đủ chữ ngay từ đầu. Nội dung dài được ưu tiên dùng gần hết khung hình và giảm cỡ chữ nếu cần. Nội dung vượt khổ ở cỡ chữ tối thiểu được trình bày qua các trang tĩnh liên tiếp. Bình luận vẫn hiện chữ theo lời đọc kèm phụ đề trên video khi còn chỗ. Tệp SRT bao gồm cả bài chính và bình luận. Ảnh ngang có thể nằm trong card nếu đủ chỗ. Ảnh dọc và ảnh cần khung lớn được hiện riêng sau lời đọc, giữ đúng tỉ lệ và không cắt mép.

## Tệp meme

| Chủ đề | Thư mục ảnh | Thư mục âm thanh |
| --- | --- | --- |
| Hài | `images/hai/` | `musics/hai/` |
| Cảm động | `images/cam-dong/` | `musics/cam-dong/` |
| Suy ngẫm | `images/suy-ngam/` | `musics/suy-ngam/` |

Thêm ít nhất một ảnh và một tệp âm thanh vào cặp thư mục của chủ đề. Tên thư mục có dấu như `Cảm động` cũng được nhận diện. Studio chọn ngẫu nhiên một ảnh và một âm thanh trong chủ đề, rồi chèn vào sau bài chính và ảnh đính kèm, trước các bình luận. Ảnh giữ trên màn hình hết thời lượng hiệu ứng, tối thiểu hai giây. Dùng CLI với `--meme hai`, `--meme cam-dong` hoặc `--meme suy-ngam`.

Chọn **Thư mục tự chọn** để dùng hai thư mục ảnh và âm thanh trên máy. Khi đã chọn một chủ đề, bạn cũng có thể thay một trong hai thư mục. Ô để trống dùng thư mục mặc định của chủ đề. Với CLI, dùng `--meme custom --meme-images <thư mục ảnh> --meme-sounds <thư mục âm thanh>`.

Emoji trong video dùng [Noto Color Emoji](https://github.com/googlefonts/noto-emoji) kèm giấy phép SIL Open Font License trong `threads_video/studio/static/`.

## Thư mục nền và hiệu ứng ảnh

Trong Studio, dùng nút **Chọn thư mục** hoặc dán đường dẫn đầy đủ vào ô tương ứng. Studio đọc trực tiếp các tệp trong thư mục trên máy. Video dài hơn bản xuất được lấy một đoạn ngẫu nhiên liên tục vừa đủ thời lượng. Video nền ngắn được lặp lại. Âm thanh gốc của video nền được tắt.

Studio phóng video nền theo đúng tỉ lệ để lấp đầy khung 1080 × 1920, rồi giữ vùng chính giữa. Video vuông như 10:10 và video ngang bị cắt đều ở hai bên. Video hẹp hơn 9:16 bị cắt ở trên và dưới.

Khi chọn thư mục hiệu ứng ảnh, Studio lấy ngẫu nhiên một âm thanh mỗi khi ảnh đính kèm xuất hiện. Âm thanh được trộn dưới lời đọc nếu ảnh nằm chung với chữ và được cắt khi ảnh chuyển cảnh. Meme dùng hiệu ứng của chủ đề đã chọn.

Với CLI, dùng `--backgrounds <thư mục>` và `--photo-sounds <thư mục>`.

## Xử lý lỗi và giới hạn

| Tình huống | Hành vi |
| --- | --- |
| Threads chỉ tải được một phần bình luận | CLI xếp hạng theo lượt tim giảm dần trong số bình luận trực tiếp đã đọc được. `scrape.comments_seen` ghi số lượng đã đọc. `--scrolls` điều chỉnh số lần cuộn tối đa, mặc định 10. |
| Không lấy được bình luận | CLI báo cảnh báo và ghi `comments: []`. Renderer vẫn dựng bài chính. Dùng `--top 0` để chủ động bỏ qua bình luận. |
| URL lỗi, bị chuyển hướng hoặc không đọc được bài | Kiểm tra URL, quyền xem và phiên đăng nhập. Khi trang chỉ trả bản xem trước phù hợp với URL, CLI lưu phần nội dung có sẵn và báo cảnh báo. |
| Ảnh không tải được hoặc đã bị di chuyển | JSON giữ URL và CLI báo cảnh báo. Bạn có thể điền đường dẫn ảnh tại máy để render lại. Avatar thiếu dùng chữ cái đầu. |
| Video nền ngắn hoặc dài | Nền ngắn được lặp. Nền dài được cắt một đoạn ngẫu nhiên với thời lượng bản xuất. Cả hai tự scale và crop giữa khung sang 9:16. Nếu một tệp nền không giải mã được, công cụ thử tệp khác trong thư mục. |
| Edge TTS trả âm thanh rỗng (`NoAudioReceived`) | Studio thử lại rồi chỉ đổi giọng cho thẻ bị lỗi nếu đã bật **Dùng giọng còn lại**. Nếu vẫn lỗi ở bình luận và bật **Giữ bình luận dưới dạng chữ**, Studio xuất bình luận đó cùng chữ và SRT để người xem đọc, rồi báo mục thiếu giọng. Bài chính vẫn cần tạo được giọng đọc nếu có lời đọc. |
| Emoji hoặc mặt cười như `:)))` trong văn bản | Nội dung hiển thị giữ biểu tượng. Khi gửi sang Edge TTS, Studio và CLI lọc biểu tượng khỏi lời đọc. |
| Dựng lại sau lỗi ở giữa video | Studio tái sử dụng các đoạn đã tạo thành công trong cùng dự án khi lời đọc, giọng và tốc độ khớp. Các đoạn được lưu tại `output/studio/<dự án>/speech-cache/`. |
| Kết nối tới Edge TTS gián đoạn hoặc dịch vụ trả lỗi HTTP | Studio và CLI thử tối đa ba lần mỗi đoạn rồi báo loại lỗi. Nếu dùng CLI, có thể chạy lại từ JSON hoặc chọn giọng còn lại bằng `--voice`. |

Threads có thể đổi cấu trúc web hoặc giới hạn số bình luận một phiên xem được. Bộ trích xuất giao diện nằm trong `dom.js`. Khi hai bình luận có số tim bằng nhau, thứ tự thu thập được giữ nguyên.

## Nền mẫu

Ảnh tạo bằng ImageGen tích hợp, lưu ở `threads_video/studio/static/coastal-road.webp`. Clip chuyển động nhẹ từ ảnh nằm ở `threads_video/studio/backgrounds/coastal-road.mp4`.

> Create one photoreal cinematic vertical portrait 9:16 still for a reusable background video in a Vietnamese short-video editing app. Birds-eye high drone view along a sweeping coastal road in northern Vietnam, an empty smooth winding highway tracing a narrow soft-edged basalt shoreline, with dense muted pine and forest greens on the right, slate teal still water on the left, rolling limestone hills receding into an atmospheric pale honey sunrise at the top. Two crisp sweeping curves visible lower middle, broad distant landscape in upper third. A quiet warm film grade with soft morning haze and diffuse golden light, moss green, deep charcoal, photographic editorial realism, no fog blocking foreground. Rich details still legible at small smartphone thumbnail size. Full bleed photograph, calm and spacious. No people, no vehicles, no text, no lettering, no logos, no graphic overlays, no borders.

## Tài liệu thư viện

- [Flask](https://flask.palletsprojects.com/en/stable/)
- [Playwright cho Python](https://playwright.dev/python/docs/library)
- [Edge TTS](https://github.com/rany2/edge-tts)
- [Pillow](https://pillow.readthedocs.io/)
- [imageio-ffmpeg](https://github.com/imageio/imageio-ffmpeg) và [FFmpeg](https://ffmpeg.org/ffmpeg.html)
