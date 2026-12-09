# PP-OCRv6 medium on Vietnamese — measured behaviour

- **Ngày đo**: 2026-12-10
- **Model**: `PP-OCRv6_det_medium.onnx` (59 MB) + `PP-OCRv6_rec_medium.onnx` (73 MB),
  `rapidocr==3.14.0`-compatible API (`rapidocr==3.10.0`), ONNX Runtime CPU
- **Máy**: Windows, CPU-only, không GPU
- **Cách đo**: ảnh tổng hợp vẽ bằng Pillow (5 cấu hình font/cỡ/màu nền × 10 câu
  tiếng Việt có đủ dấu), chạy `OCRAdapter.extract_text_regions` thật rồi so với
  ground truth. Không dùng LLM.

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
hiển thị. Nếu cần chữ tiếng Việt đúng, phải dùng recognizer được train cho tiếng
Việt (ví dụ VietOCR/PaddleOCR `vi`), không thể vá bằng hậu xử lý. Bước khôi phục
dấu hiện tại chỉ là phương án giảm thiểu cho luồng dịch ảnh sang ngôn ngữ khác,
nơi bản dịch (không phải chữ OCR) mới là thứ người dùng đọc.
