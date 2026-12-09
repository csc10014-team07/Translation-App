# PP-OCRv6 medium on Vietnamese — measured behaviour

- **Ngày đo**: 2026-12-10
- **Model**: `PP-OCRv6_det_medium.onnx` (59 MB) + `PP-OCRv6_rec_medium.onnx` (73 MB),
  `rapidocr==3.14.0`-compatible API (`rapidocr==3.10.0`), ONNX Runtime CPU
- **Máy**: Windows, CPU-only, không GPU
- **Cách đo**: ảnh tổng hợp vẽ bằng Pillow (5 cấu hình font/cỡ/màu nền × 10 câu
  tiếng Việt có đủ dấu), chạy `OCRAdapter.extract_text_regions` thật rồi so với
  ground truth. Không dùng LLM.
- **Lưu ý về ảnh đo**: các ảnh ở mục "Kết quả" bên dưới chỉ cao 88 px, tức là cạnh
  ngắn < 736 px nên detector **phóng to ảnh ~5×** và tách một dòng thành nhiều box
  chồng lấn. Điều này làm chữ bị lặp (`Quán cà p` + `phê s` + `sữa đá`). Số liệu ở
  mục cuối ("VietOCR cho tiếng Việt") đo lại ở kích thước ảnh điện thoại thật.

## Vì sao chữ tiếng Việt bị mất dấu

Vocabulary nằm trong metadata ONNX của model đọc (`character`, 18.708 mục) chỉ có
**23/67 chữ tiếng Việt**:

```
có    : à á ã ă â è é ê ì í ĩ ò ó õ ô ồ ơ ù ú ũ ư ý đ
thiếu : ả ạ ằ ắ ẳ ẵ ặ ầ ấ ẩ ẫ ậ ẻ ẽ ẹ ề ế ể ễ ệ ỉ ị ỏ ọ ố ổ ỗ ộ
        ờ ớ ở ỡ ợ ủ ụ ừ ứ ử ữ ự ỳ ỷ ỹ ỵ
```

Không có dấu tổ hợp (combining marks) thay thế. Nghĩa là model **không thể** sinh
ra `hỏi`, `ngã`, `nặng`, `ế`, `ộ`, `ữ`, `ờ`… — không phải lỗi cấu hình hay thiếu
dict, mà là giới hạn của bộ ký tự đã train.

## Kết quả (50 ảnh)

| Chỉ số | Kết quả |
| :--- | ---: |
| Khớp tuyệt đối với ground truth | 3/50 (6%) |
| Chỉ sai dấu (phần chữ cái còn nguyên) | 4/50 (8%) |
| Guard `_is_restore_only` chấp nhận bản khôi phục đúng | 45/50 (90%) |
| OCR trả rỗng | 0/50 |

Ví dụ thật (Arial 40px, nền trắng):

```
Quán cà phê sữa đá             -> Quán cà phê s sũa đá
Trường đại học Bách khoa Hà Nội -> Trưng đi hc Bách k khoa Hà Ni
Phở bò tái nạm gầu             -> Ph bò tái r nm gu
Khuyến mãi giảm giá 20%        -> Khuyn mãi gim giá 20%
Đường Nguyễn Huệ, Quận 1       -> Đưòng Nguyn Huê, Qun
Mở cửa 8:00 - 22:00            -> M a 8:00 -22:00
```

Sai không chỉ ở dấu: nhiều chữ cái bị **mất hoặc đổi** (`sữa`→`sa`, `cửa`→`a`,
`chả`→`ch`), nên chỉ 8% trường hợp là "chỉ thiếu dấu".

## Hệ quả cho bước khôi phục dấu bằng LLM

- Guard chấp nhận 10/12 chuỗi méo thật ở trên, tức là **guard không phải nút cổ
  chai**: nó cho phép sửa, nhưng để sửa đúng thì LLM phải **tái tạo** chữ đã mất
  từ ngữ cảnh.
- Với từ phổ biến (`sữa đá`, `khuyến mãi`, `mở cửa`) việc tái tạo là khả thi.
- Với tên riêng/địa danh (`Nguyễn Huệ`, `Bách khoa`) LLM có thể đoán sai; không có
  ground truth để kiểm chứng trong runtime.
- Hai dòng bị phá quá nặng (`M a`, `M ca` cho "Mở cửa") bị guard loại — chấp nhận
  giữ nguyên bản OCR còn hơn thay bằng câu bịa.

## Tốc độ (CPU, cùng máy)

| Ảnh | Thời gian |
| :--- | ---: |
| 760×560, 8 dòng, lần đầu (nạp model) | 6.5 s |
| 760×560, 8 dòng, lần sau | 4.4 s |
| 1 dòng (trung bình 50 ảnh) | 9.4 s |

Thời gian trên **chưa gồm** dịch TranslateGemma và render.

## Kết luận

PP-OCRv6 medium **không đọc được tiếng Việt có dấu** ở mức dùng được cho văn bản
hiển thị: vocabulary của model thiếu 44/67 chữ, không thể vá bằng hậu xử lý. Vì
vậy luồng tiếng Việt giữ PP-OCRv6 để **dò box** và dùng **VietOCR** để **đọc chữ**
(xem mục tiếp theo), còn các ngôn ngữ khác vẫn đọc bằng PP-OCRv6.

## VietOCR cho tiếng Việt (đo lại ở kích thước thật)

- **Ngày đo**: 2026-12-10
- **Model**: PP-OCRv6 det medium (box) + `vgg_transformer.pth` (145 MiB,
  `brianhuster/VietnameseOCR`) của VietOCR qua `vietocr==0.3.13`, torch 2.15 CPU
- **Cách đo**: đúng 50 ảnh như trên nhưng vẽ ở kích thước ảnh điện thoại
  (1600×1000 … 2200×1400, font 60–110 px), chạy thật
  `OCRAdapter.extract_text_regions(..., language_hint="vi")`

| Chỉ số | Kết quả |
| :--- | ---: |
| Khớp tuyệt đối với ground truth | **42/50 (84%)** |
| Đúng phần chữ cái, chỉ sai dấu/hoa-thường | **48/50 (96%)** |
| Guard `_is_restore_only` chấp nhận bản đúng | 50/50 (100%) |
| Detector trả đúng 1 box/dòng | 50/50 |
| OCR trả rỗng | 0/50 |

8 ảnh sai còn lại:

```
Trường đại học Bách khoa Hà Nội -> Trường đại học bách khoa hà nội   (5 ảnh: mất hoa)
Bánh mì thịt nướng              -> Bánh mì thịt nương               (mất chữ "g")
Mở cửa 8:00 - 22:00             -> Mở cửa 8:00 22:00                (mất dấu "-")
Mở cửa 8:00 - 22:00             -> Mở cửa 8:00-22:00                (mất khoảng trắng)
```

Nghĩa là phần **dấu tiếng Việt đã đúng**; lỗi còn lại là hoa/thường, một chữ cái
bị rơi, và khoảng trắng — đúng loại lỗi mà bước khôi phục bằng LLM sửa được.

### Tốc độ

| Việc | Thời gian |
| :--- | ---: |
| Nạp VietOCR lần đầu (torch + weights) | 4.5 s |
| VietOCR đọc 1 dòng | ~0.19 s |
| PP-OCRv6 det, ảnh 2000×1300, 5 dòng | ~10 s |

VietOCR chạy CPU, **0 MB VRAM**. Chi phí thời gian chủ yếu vẫn là detector.

### Box chồng lấn ở ảnh nhỏ

Ảnh có cạnh ngắn < 736 px bị detector phóng to và tách dòng, nên
`merge_same_line_boxes` (trong `backend/app/models/ocr_boxes.py`) gộp các box
cùng dòng mà chồng nhau theo trục x trước khi đọc, cho **mọi** ngôn ngữ.
Kiểm chứng thật với tiếng Việt: ảnh 420×90 cho 3 box chồng lấn (đọc riêng sẽ ra
`Quán cà p phê s sữa đá`), sau khi gộp còn 1 box và đọc đúng
`Quán cà phê sữa đá`.

## Nhánh ngôn ngữ khác (PP-OCRv6 rec)

Đo cùng cách, mỗi ngôn ngữ 5 câu, ba kích thước ảnh, `language_hint` đúng ngôn ngữ.
Nhánh này vẫn gọi **một** lần PP-OCRv6 det + cls + rec như trước, không chạy VietOCR.
Với box bị tách dòng, nhánh này đọc lại vùng đã gộp bằng chính
`crop_text_regions` + `recognize_txt` của engine (không chạy lại detector).

| Ngôn ngữ | 1800×1200 | 500×110 | 420×90 |
| :--- | ---: | ---: | ---: |
| en | 5/5 khớp | 5/5 khớp | 5/5 khớp |
| zh | 5/5 khớp | 5/5 khớp | 5/5 khớp |
| ja | 5/5 khớp | 5/5 khớp | 5/5 khớp |
| ko | **0/5** | **0/5** | **0/5** |

- Ở 420×90 (cỡ detector chắc chắn tách dòng), sau khi gộp cả 15 ảnh en/zh/ja đều
  còn **đúng 1 box/dòng** và khớp tuyệt đối; trước khi dùng chung, nhánh này đọc
  riêng từng mảnh và lặp chữ hoặc cắt số (`8:00 - 2` + `22:00`).
- Tiếng Hàn **không** được hỗ trợ bởi recognizer này: `커피 우유` → rỗng,
  `금연` → `石号`, `영업시간 8:00 - 22:00` → `01 0 00 2:00`. Nguyên nhân là bộ ký
  tự của model không có Hangul, không liên quan tới thay đổi VietOCR: chạy đúng
  các ảnh đó trên commit `2e78fa1` (trước thay đổi) cho ra **cùng một chuỗi**.
  Gộp box không sửa được vì lỗi nằm ở bộ ký tự, không ở hình học.
- Dòng tiếng Nhật **không có kana** bị `detect_language` xếp là `zh`
  (ví dụ `禁煙` → `zh`). Không ảnh hưởng app vì app gửi `source_language`; chỉ ảnh
  hưởng khi gọi API mà bỏ trống ngôn ngữ nguồn.

