# Báo Cáo Đánh Giá Hệ Thống (Benchmark Evaluation Report)

- **Thời gian chạy**: `2026-12-03T19:11:49.076972`
- **Môi trường**: Linux / Multimodal Translation System

## 1. Bảng Tổng Hợp Chỉ Số

| Module | Chỉ Số (Metric) | Kết Quả | Trạng Thái |
| :--- | :--- | :--- | :--- |
| **TranslateGemma (MT)** | - | - | N/A |
| **Context Presets** | - | - | N/A |
| **PhoASR (Speech)** | - | - | N/A |
| **Edge-TTS (Speech)** | Tỷ lệ tổng hợp thành công | **100.0%** | Hoàn tất |
| | Độ trễ trung bình | **903.3 ms** | Hoàn tất |
| | Real-Time Factor (RTF) | **0.167x** | Hoàn tất |
| | Round-trip WER (PhoASR) | **6.07** | Hoàn tất |

## 2. Nguồn Dữ Liệu

- **tts**: source=`cache`, returned=`10`, available=`851`, meets_100=`False`, license=`CC-BY-4.0`

## 3. Ghi Chú & Khuyến Nghị

- Các bộ dữ liệu chưa đạt tối thiểu 100 mẫu: tts.
- TTS WER/CER là round-trip qua PhoASR, không phải điểm MOS; chỉ phản ánh mức độ giữ nội dung sau tổng hợp.
- QED trong Context có license research-only; cần ghi rõ khi công bố kết quả.
- Nếu mô hình chưa nạp weights, chạy `python backend/scripts/download_models.py` để bổ sung weights.
- Xem chi tiết từng câu kiểm thử tại: `tts_roundtrip.json`.