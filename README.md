> **Lưu ý về mạng:** Edge-TTS gửi nội dung cần đọc sang dịch vụ cloud của Microsoft (cần Internet). Các mô hình AI còn lại chạy hoàn toàn trên máy của bạn.

---

## 1. Yêu cầu hệ thống

| Thành phần | Tối thiểu | Khuyến nghị |
| --- | --- | --- |
| Hệ điều hành | Windows 10/11, Ubuntu/Linux, macOS | Windows + WSL2 hoặc Ubuntu |
| Python | 3.10+ | 3.11 – 3.12 |
| Node.js | 18+ (kèm `npm`) | 20 LTS |
| Git | Có | Bản mới nhất |
| RAM | 8 GB | 16 GB trở lên |
| Dung lượng trống | ~12 GB (model ~5 GB + thư viện Python) | 20 GB |
| GPU | Không bắt buộc (chạy CPU vẫn được, chậm hơn) | NVIDIA có CUDA 12+ |
| Điện thoại | Android | Android |
| Internet | Cần cho lần cài đặt đầu tiên, tải model và tính năng đọc to | |

> Nếu máy không có GPU NVIDIA, hệ thống vẫn chạy bình thường bằng CPU, tuy nhiên tốc độ dịch/OCR sẽ chậm hơn.

---

## 2. Cài các công cụ cần thiết

### 2.1. Kiểm tra phiên bản

Mở terminal (trên Windows có thể dùng **PowerShell** hoặc **Git Bash**):

```bash
git --version
python --version
node -v
npm -v
```

Nếu lệnh nào báo lỗi "không tìm thấy", hãy cài công cụ đó:

- **Git**: tải tại https://git-scm.com/downloads
- **Python 3.10+**: tải tại https://www.python.org/downloads/
  - Trên Windows: khi cài, **tích chọn "Add Python to PATH"**.
  - Trên Ubuntu: `sudo apt update && sudo apt install python3 python3-venv python3-pip`
- **Node.js 18+**: tải bản LTS tại https://nodejs.org/
  - Trên Ubuntu có thể dùng: `sudo apt install nodejs npm`

### 2.2. Cài Expo Go trên điện thoại (nếu dùng điện thoại thật)

- **Android**: mở Google Play, tìm **Expo Go** và cài đặt.

---

## 3. Tải mã nguồn

Di chuyển tới thư mục bạn muốn đặt dự án, rồi chạy:

```bash
git clone <repo-url>
cd Translation-App
```

Thay `<repo-url>` bằng đường dẫn kho mã nguồn mà bạn nhận được.

Từ đây, mọi lệnh trong tài liệu được chạy từ **thư mục gốc `Translation-App/`**, trừ khi có ghi chú khác.

---

## 4. Cài đặt backend

### 4.1. Tạo môi trường ảo Python

Tạo virtualenv ở thư mục gốc dự án:

**Linux / macOS / WSL / Git Bash:**

```bash
python3 -m venv .venv
source .venv/bin/activate
```

**Windows PowerShell:**

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

Nếu PowerShell báo lỗi chính sách thực thi script, chạy lệnh sau rồi kích hoạt lại:

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

Sau khi kích hoạt, dấu nhắc terminal sẽ có tiền tố `(.venv)`.

### 4.2. Cài thư viện Python

```bash
pip install --upgrade pip
pip install -r backend/requirements.txt
```

Giải thích:

- `backend/requirements.txt` chứa toàn bộ thư viện Python cần thiết: FastAPI, PyTorch, transformers, llama-cpp-python, pocket-tts, edge-tts, `huggingface_hub` (dùng để tải model ở mục 5), `pytest` và `ruff` (dùng để kiểm thử/chất lượng mã nguồn).
- `llama-cpp-python` có thể được tải dưới dạng bản build sẵn, hoặc biên dịch từ mã nguồn — bước này có thể mất vài phút. Trên Windows, nếu biên dịch lỗi, hãy cài **CMake** và **Visual Studio Build Tools (Desktop development with C++)** trước khi chạy lại lệnh cài.

---

## 5. Tải các mô hình AI

Từ thư mục gốc dự án, chạy (vẫn trong môi trường ảo đang kích hoạt):

```bash
python backend/scripts/download_models.py --models-dir ./models --tts-languages english
```

Script sẽ tải:

| Thành phần | Vị trí sau khi tải | Kích thước |
| --- | --- | --- |
| PhoASR (nhận dạng giọng nói tiếng Việt) | `models/phoasr/` | ~1 GB |
| TranslateGemma 4B Q5_K_M (dịch văn bản) | `models/gemma/translategemma-4b-it.Q5_K_M.gguf` | ~2.8 GB |
| TranslateGemma vision encoder (OCR ảnh) | `models/gemma/translategemma-4b-it.mmproj-f16.gguf` | ~0.85 GB |
| Pocket TTS tiếng Anh (tùy chọn cho nhân bản giọng) | cache Hugging Face (`~/.cache/huggingface/`) | vài trăm MB |

Ghi chú:

- **Bắt buộc** phải có cả file `mmproj-f16.gguf`; nếu thiếu, endpoint OCR ảnh (`POST /api/ocr`) sẽ trả lỗi 503.
- Nếu tải bị đứt giữa chừng, chỉ cần chạy lại đúng lệnh trên; script sẽ kiểm tra file đã tải đủ và bỏ qua chúng.
- Muốn tải Pocket TTS cho nhiều ngôn ngữ hơn: đổi `--tts-languages english` thành danh sách, ví dụ `--tts-languages english french german`, hoặc `all`.
- Nếu không cần Pocket TTS (chỉ dùng Edge-TTS), thêm `--skip-tts`.
- Kiểm tra lại sau khi tải:
  ```bash
  ls models/gemma
  ls models/phoasr
  ```
  Bạn phải thấy 2 file `.gguf` trong `models/gemma` và các file model trong `models/phoasr`.

---

## 6. Cấu hình backend

Tạo file cấu hình `.env` từ mẫu:

**Linux / macOS / WSL / Git Bash:**

```bash
cp backend/.env.example backend/.env
```

**Windows PowerShell:**

```powershell
Copy-Item backend\.env.example backend\.env
```

Mở `backend/.env` bằng trình soạn thảo bất kỳ và điền đường dẫn model cho đúng.

> **Lưu ý về đường dẫn:** backend được khởi chạy từ thư mục `backend/`, nên các đường dẫn tương đối được tính từ `backend/`. Vì vậy phải dùng `../models/...` (hoặc đường dẫn tuyệt đối), **không dùng** `./models/...`.

Ví dụ nội dung `backend/.env` cho máy chạy CPU (không có GPU NVIDIA):

```dotenv
MODELS_DIR=../models
PHOASR_MODEL_ID=Qualcomm-AI-Research/PhoASR-whisper-small
PHOASR_LOCAL_DIR=../models/phoasr
DEVICE=cpu
GEMMA_GGUF_PATH=../models/gemma/translategemma-4b-it.Q5_K_M.gguf
GEMMA_MMPROJ_PATH=../models/gemma/translategemma-4b-it.mmproj-f16.gguf
GEMMA_N_CTX=4096
GEMMA_N_GPU_LAYERS=0
MAX_AUDIO_DURATION_S=30.0
ALLOW_ONLINE_FALLBACK=false
EDGE_TTS_ENABLED=true
HOST=0.0.0.0
PORT=8000
```

Nếu có GPU NVIDIA và đã cài CUDA, đổi thành:

```dotenv
DEVICE=cuda
GEMMA_N_GPU_LAYERS=-1
```

Giải thích các biến:

| Biến | Ý nghĩa |
| --- | --- |
| `MODELS_DIR` | Thư mục gốc chứa model |
| `PHOASR_LOCAL_DIR` | Thư mục model PhoASR đã tải |
| `GEMMA_GGUF_PATH` | Đường dẫn file model dịch TranslateGemma |
| `GEMMA_MMPROJ_PATH` | Đường dẫn vision encoder cho OCR ảnh |
| `DEVICE` | `cpu` hoặc `cuda` (nếu CUDA không dùng được, hệ thống tự chuyển về CPU) |
| `GEMMA_N_CTX` | Kích thước context window của model dịch |
| `GEMMA_N_GPU_LAYERS` | Số lớp đưa lên GPU; `-1` = tất cả, `0` = chạy CPU |
| `MAX_AUDIO_DURATION_S` | Độ dài tối đa mỗi đoạn ghi âm (giây) |
| `ALLOW_ONLINE_FALLBACK` | Cho phép dự phòng dịch online hay không (mặc định tắt) |
| `EDGE_TTS_ENABLED` | Bật/tắt giọng đọc Edge-TTS (cần Internet) |
| `HOST`, `PORT` | Địa chỉ và cổng máy chủ backend |
| `API_KEY` | Nếu đặt, mọi API (trừ `/health`, `/docs`) sẽ yêu cầu header `X-API-Key`. **Để trống** khi dùng với mobile app |

> Không chia sẻ hoặc commit file `backend/.env` lên kho mã nguồn.

---

## 7. Chạy backend

Mở **Terminal 1**, kích hoạt môi trường ảo (nếu chưa) và chạy backend từ thư mục `backend/`:

**Linux / macOS / WSL / Git Bash:**

```bash
source .venv/bin/activate
cd backend
../.venv/bin/python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

**Windows PowerShell:**

```powershell
.\.venv\Scripts\Activate.ps1
cd backend
..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Lần khởi động đầu tiên sẽ nạp các mô hình AI, có thể mất vài phút. Hãy chờ đến khi log hiện thông báo tương tự:

```
All startup models loaded.
Uvicorn running on http://0.0.0.0:8000
```

### 7.1. Kiểm tra backend

Mở **Terminal 2** (không cần kích hoạt venv cho các lệnh kiểm tra):

```bash
curl http://localhost:8000/health
```

Kết quả trả về là JSON có `"status":"ok"`, `"device"`, và `"models_loaded"`. Kiểm tra trong `models_loaded`:

- `asr: true` — PhoASR đã nạp
- `translation: true` — TranslateGemma đã nạp
- `vision_ocr: true` — vision encoder sẵn sàng cho OCR ảnh

Nếu `vision_ocr` là `false`, hãy kiểm tra lại đường dẫn `GEMMA_MMPROJ_PATH` và file `mmproj`.

Mở tài liệu API tương tác (Swagger) trên trình duyệt:

```
http://localhost:8000/docs
```

Tại đây bạn có thể gọi thử `POST /api/translate`, `POST /api/tts`, `POST /api/asr`… ngay trên trình duyệt.

### 7.2. Chạy kiểm tra nhanh toàn bộ API

```bash
python backend/scripts/smoke_test.py --base http://localhost:8000
```

Script sẽ lần lượt kiểm tra `/health`, `/api/metrics`, dịch văn bản, đọc to, nhận dạng giọng nói và gọi đồng thời. Mỗi dòng in ra `PASS`/`FAIL` kèm thời gian xử lý.

Muốn kiểm tra ASR với giọng thật, ghi một đoạn âm thanh ngắn (`.wav`, `.mp3`, `.m4a`) rồi chạy:

```bash
python backend/scripts/smoke_test.py --base http://localhost:8000 --audio duong/dan/ghi_am.m4a
```

---

## 8. Kết nối điện thoại tới backend

Backend đang lắng nghe trên cổng `8000` của máy tính. Bạn cần chọn một cách để điện thoại gọi được tới máy tính.

### Cách A — Cùng mạng Wi-Fi (đơn giản nhất)

1. Đảm bảo điện thoại và máy tính dùng **cùng một mạng Wi-Fi**.
2. Tìm địa chỉ IP cục bộ của máy tính:
   - **Windows**: `ipconfig` → xem mục `IPv4 Address` (ví dụ `192.168.1.10`).
   - **Linux**: `hostname -I`
   - **macOS**: `ipconfig getifaddr en0`
3. Mở khoá tường lửa cho cổng 8000 nếu cần:
   - **Windows**: khi lần đầu chạy uvicorn, bấm **Allow access** trên hộp thoại Windows Firewall. Hoặc thêm thủ công rule cho TCP cổng 8000.
   - **Ubuntu**: `sudo ufw allow 8000/tcp`
   - **macOS**: cho phép Python nhận kết nối đến trong System Settings → Network → Firewall.
4. Từ điện thoại mở trình duyệt và truy cập:
   ```
   http://<IP-máy-tính>:8000/health
   ```
   Ví dụ: `http://192.168.1.10:8000/health`. Nếu thấy JSON nghĩa là đã kết nối được.

### Cách B — Dùng Tailscale Funnel (điện thoại dùng 4G hoặc mạng khác)

Dùng cách này khi điện thoại không cùng Wi-Fi với máy tính.

1. Cài **Tailscale** trên máy tính: https://tailscale.com/download
2. Đăng nhập Tailscale trên máy tính.
3. Bật HTTPS và Funnel cho tailnet của bạn trong trang quản trị Tailscale (https://login.tailscale.com/admin) nếu được yêu cầu.
4. Trên máy tính, chạy:
   ```bash
   tailscale funnel --bg --yes 8000
   tailscale funnel status
   ```
5. Lệnh `status` sẽ in ra URL công khai dạng:
   ```
   https://<ten-may>.<ten-tailnet>.ts.net
   ```
6. Mở URL đó trên trình duyệt điện thoại, thêm `/health` để kiểm tra:
   ```
   https://<ten-may>.<ten-tailnet>.ts.net/health
   ```
7. Khi không cần nữa, tắt Funnel:
   ```bash
   tailscale funnel reset
   ```

> **Cảnh báo:** Tailscale Funnel đưa backend ra Internet công khai. Không dùng cho dữ liệu nhạy cảm khi chưa bật `API_KEY` và các biện pháp bảo vệ khác. Nếu chỉ muốn truy cập trong mạng riêng của bạn, hãy dùng chế độ chia sẻ tailnet thay vì Funnel.

---

## 9. Cài đặt và chạy mobile app

### 9.1. Trỏ app tới backend của bạn

Mobile app đọc địa chỉ backend từ file `mobile/src/config/api.ts` (app **không** đọc file `.env`). Mở file đó và sửa 2 dòng:

```ts
export const API_BASE_URL = 'http://<dia-chi-backend>:8000';
export const WS_BASE_URL = 'ws://<dia-chi-backend>:8000/ws/stream';
```

Chọn đúng cặp URL theo cách bạn đã kết nối ở mục 8:

| Cách chạy app | `API_BASE_URL` | `WS_BASE_URL` |
| --- | --- | --- |
| Điện thoại thật cùng Wi-Fi | `http://<IP-máy-tính>:8000` | `ws://<IP-máy-tính>:8000/ws/stream` |
| Tailscale Funnel | `https://<ten-may>.<ten-tailnet>.ts.net` | `wss://<ten-may>.<ten-tailnet>.ts.net/ws/stream` |
| Android emulator trên cùng máy | `http://10.0.2.2:8000` | `ws://10.0.2.2:8000/ws/stream` |
| Expo Web trên cùng máy | `http://localhost:8000` | `ws://localhost:8000/ws/stream` |

Lưu ý:

- Với Tailscale, luôn dùng `https://` cho API và `wss://` cho WebSocket.
- Với địa chỉ IP LAN, dùng `http://` và `ws://`.
- Không thêm dấu `/` ở cuối `API_BASE_URL`.

### 9.2. Cài thư viện và chạy Expo

Mở **Terminal 3** (không cần venv):

```bash
cd mobile
npm install
npx expo start -c
```

- `-c` xoá cache Expo để chắc chắn app nhận cấu hình `api.ts` mới.
- Nếu `npm install` gặp lỗi, hãy thử xoá `node_modules` và `package-lock.json` rồi chạy lại; trên Windows nên chạy bằng Git Bash hoặc PowerShell có quyền phù hợp.

### 9.3. Mở app trên điện thoại / emulator

Sau khi Expo dev server chạy, terminal sẽ hiện mã QR:

- **Android**: mở **Expo Go**, chọn **Scan QR code**, quét mã trên terminal.
- **Android emulator**: bấm phím `a` trong terminal Expo (emulator phải đang chạy sẵn).
- **Web**: bấm phím `w`.

Lần đầu mở app, cấp quyền micro và camera khi được hỏi.

> **Expo Go và development build:**
> - Trong **Expo Go**, các tính năng dịch văn bản, đọc to, ghi âm rồi nhận dạng, chụp ảnh OCR, nhân bản giọng đều dùng được.
> - Tính năng **nghe trực tiếp (hiện chữ theo thời gian thực khi nói)** cần native module `react-native-live-audio-stream`, hiện không có trong Expo Go. Trong Expo Go, app sẽ tự chuyển sang chế độ "ghi rồi nhận dạng" (chữ hiện sau khi bấm dừng). Để dùng live streaming, hãy tạo development build ở phần Phụ lục B.

---

## 10. Kiểm tra toàn bộ hệ thống

Thực hiện lần lượt các bước dưới đây trên app mobile để xác nhận mọi thứ hoạt động:

1. **Dịch văn bản**: nhập `Hôm nay trời đẹp quá.`, chọn đích `English`, bấm **Dịch**. Kết quả phải là bản dịch tiếng Anh.
2. **Ngữ cảnh**: mở **Thêm ngữ cảnh**, chọn một ngữ cảnh (ví dụ Medical / IT) hoặc nhập ghi chú, dịch lại và quan sát cách hành văn thay đổi.
3. **Đọc to**: bấm nút loa trên thẻ kết quả. Cần Internet để Edge-TTS tạo âm thanh.
4. **Nhận dạng giọng nói**: cấp quyền micro, thu âm một câu tiếng Việt rồi dừng. Backend nhận dạng và điền văn bản; sau đó bấm dịch.
5. **OCR ảnh**: mở camera hoặc thư viện ảnh, chụp/chọn ảnh có chữ, chọn đúng ngôn ngữ nguồn (OCR hỗ trợ tốt `vi`, `en`, `ja`, `zh`), kéo khung quanh vùng cần đọc nếu muốn, rồi xác nhận. Văn bản trích xuất sẽ được đưa vào ô dịch.
6. **Nhân bản giọng nói** (tùy chọn): ghi khoảng 5 giây giọng mẫu, sau đó dịch sang tiếng Anh và bấm đọc to. Nếu Pocket TTS đã được tải (mục 5), giọng đọc sẽ mô phỏng giọng mẫu.
7. **Streaming thời gian thực** (chỉ với development build): mở chế độ nghe trực tiếp, nói xong câu, app hiển thị chữ tạm thời, bản dịch và phát âm thanh trả về.

Nếu một bước thất bại, xem mục 11 để tìm nguyên nhân.

---

## 11. Xử lý lỗi thường gặp

| Hiện tượng | Nguyên nhân thường gặp | Cách khắc phục |
| --- | --- | --- |
| Log báo không tìm thấy file GGUF | Đường dẫn trong `backend/.env` sai, hoặc dùng `./models/...` khi chạy từ `backend/` | Sửa thành `../models/...` hoặc đường dẫn tuyệt đối; khởi động lại backend |
| `vision_ocr: false`, gọi `/api/ocr` trả 503 | Thiếu file `translategemma-4b-it.mmproj-f16.gguf` | Chạy lại script tải model, kiểm tra `models/gemma` và `GEMMA_MMPROJ_PATH` |
| Log báo fallback về CPU dù đặt `DEVICE=cuda` | Máy không có GPU NVIDIA, chưa cài driver/CUDA, hoặc GPU không tương thích | Cài driver NVIDIA + CUDA, hoặc chấp nhận `DEVICE=cpu` để chạy chậm hơn |
| Backend khởi động rất lâu lần đầu | Đang nạp model vào RAM/VRAM | Chờ log `All startup models loaded.`; lần sau khởi động nhanh hơn |
| `Address already in use` / cổng 8000 bận | Có tiến trình khác đang dùng cổng 8000 | Tắt tiến trình cũ, hoặc đổi `PORT` trong `.env` rồi cập nhật URL trong `mobile/src/config/api.ts` và lệnh khởi chạy |
| Điện thoại không kết nối được backend | Khác Wi-Fi, sai IP, firewall chặn cổng 8000, hoặc Funnel chưa bật | Kiểm tra `http://<IP>:8000/health` từ trình duyệt điện thoại; mở firewall; xác nhận `tailscale funnel status` nếu dùng Funnel |
| App báo lỗi mạng / timeout | Sai URL trong `api.ts`, quên `npx expo start -c`, hoặc backend chưa chạy | Sửa `api.ts`, chạy lại Expo với `-c`, kiểm tra `/health` |
| Lỗi `401 Invalid or missing API key` | Đã đặt `API_KEY` trong `.env` nhưng app không gửi header | Xoá/để trống `API_KEY` trong `backend/.env` rồi khởi động lại backend |
| Đọc to (TTS) thất bại | Không có Internet, `EDGE_TTS_ENABLED=false`, hoặc ngôn ngữ không được hỗ trợ | Kiểm tra kết nối mạng, bật `EDGE_TTS_ENABLED=true`, dùng ngôn ngữ trong danh sách hỗ trợ |
| Nhân bản giọng không hoạt động | Chưa tải Pocket TTS cho ngôn ngữ đó, hoặc ghi âm quá ngắn/nhiễu | Tải lại bằng `--tts-languages english` (hoặc ngôn ngữ cần); ghi mẫu ~5 giây rõ tiếng |
| ASR trả kết quả rỗng hoặc sai | Không phải tiếng Việt, âm thanh quá nhỏ/quá ngắn, hoặc không có tiếng nói | Nói rõ, dài hơn 1 giây; lưu ý ASR **chỉ hỗ trợ tiếng Việt** |
| Live streaming báo cần development build | Đang chạy trong Expo Go | Dùng chế độ ghi rồi nhận dạng, hoặc tạo development build (Phụ lục B) |
| OCR đọc sai chữ / trả rỗng | Chọn sai ngôn ngữ nguồn, ảnh mờ, chữ quá nhỏ | Chọn đúng ngôn ngữ nguồn (`vi/en/ja/zh`), chụp rõ và kéo khung sát vùng chữ |

---

## 12. Dừng hệ thống, bảo mật và giới hạn

### 12.1. Dừng hệ thống

- **Backend**: quay lại Terminal 1 và nhấn `Ctrl + C`.
- **Expo**: quay lại Terminal 3 và nhấn `Ctrl + C`.
- **Tailscale Funnel** (nếu dùng):
  ```bash
  tailscale funnel reset
  ```
- **Thoát môi trường ảo**: gõ `deactivate`.

### 12.2. Bảo mật và quyền riêng tư

- File âm thanh và ảnh gửi lên backend được xử lý trong bộ nhớ và không lưu lại.
- Các mô hình AI chạy cục bộ trên máy của bạn.
- **Edge-TTS** gửi văn bản cần đọc sang máy chủ của Microsoft.
- **Tailscale Funnel** là địa chỉ công khai; bất kỳ ai có URL đều gọi được API (trừ khi bật `API_KEY`). Chỉ dùng khi cần thiết và tắt sau khi xong.
- Không đưa file `backend/.env` hay thư mục `models/` lên kho mã nguồn công khai.

### 12.3. Giới hạn của hệ thống

- **Nhận dạng giọng nói (ASR)**: chỉ tiếng Việt.
- **Dịch văn bản**: 11 ngôn ngữ — `vi`, `en`, `zh`, `ja`, `ko`, `fr`, `de`, `es`, `pt`, `ru`, `it`.
- **OCR ảnh**: app mở cho `vi`, `en`, `ja`, `zh`; cần chỉ định đúng ngôn ngữ nguồn.
- **Đọc to**: Edge-TTS hỗ trợ 11 ngôn ngữ trên; nhân bản giọng Pocket TTS hỗ trợ `en`, `fr`, `de`, `es`, `pt`, `it` (và `nl` chỉ cho TTS, không dùng để dịch).
- Không hỗ trợ tự động nhận diện ngôn ngữ nguồn.

---

## Phụ lục A — Dùng GPU NVIDIA (tùy chọn)

Nếu máy có GPU NVIDIA:

1. Cài driver NVIDIA mới nhất và CUDA Toolkit 12+ theo hướng dẫn của NVIDIA.
2. Cài PyTorch bản CUDA nếu bản cài mặc định chưa hỗ trợ GPU (xem https://pytorch.org/get-started/locally/).
3. Trong `backend/.env`, đặt:
   ```dotenv
   DEVICE=cuda
   GEMMA_N_GPU_LAYERS=-1
   ```
4. Khởi động lại backend và kiểm tra `http://localhost:8000/health` — `device` phải là `cuda`.
5. Nếu vẫn tự chuyển về CPU, kiểm tra log để biết lý do (driver chưa đúng, GPU quá cũ, hoặc hết VRAM). Có thể giảm `GEMMA_N_GPU_LAYERS` xuống một giá trị dương (ví dụ `20`) để chỉ đưa một phần model lên GPU.

## Phụ lục B — Development build cho live streaming (tùy chọn)

Tính năng nghe trực tiếp cần native module `react-native-live-audio-stream`, vì vậy cần build app riêng thay vì Expo Go.

**Android** (cần Android Studio + Android SDK, và một emulator hoặc điện thoại bật USB debugging):

```bash
cd mobile
npx expo run:android
```

Sau khi build lần đầu, bạn có thể chạy lại bằng `npx expo start` và mở app đã cài trên thiết bị/emulator. Xem thêm tài liệu Expo: https://docs.expo.dev/develop/development-builds/introduction/

## Phụ lục C — Kiểm tra chất lượng mã nguồn (tùy chọn)

Từ thư mục gốc dự án, với venv đã kích hoạt (các công cụ đã được cài cùng `backend/requirements.txt`):

```bash
python scripts/check.py
python -m pytest backend/tests -m "not slow"
```

Kiểm tra kiểu dữ liệu mobile (cần cài thư viện mobile trước):

```bash
cd mobile
npm run typecheck
```
