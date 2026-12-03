# Báo Cáo Đánh Giá Hệ Thống (Benchmark Evaluation Report)

- **Thời gian chạy**: `2026-12-03T18:05:17.222445`
- **Môi trường**: Linux / Multimodal Translation System

## 1. Bảng Tổng Hợp Chỉ Số

| Module | Chỉ Số (Metric) | Kết Quả | Trạng Thái |
| :--- | :--- | :--- | :--- |
| **TranslateGemma (MT)** | - | - | N/A |
| **Context Presets** | - | - | N/A |
| **PhoASR (Speech)** | Word Error Rate (WER) | **8.36** | Hoàn tất |
| | Character Error Rate (CER) | **5.0** | Hoàn tất |
| | Real-Time Factor (RTF) | **0.095x** | Hoàn tất |
| **Edge-TTS (Speech)** | - | - | N/A |

## 2. Nguồn Dữ Liệu

- **asr**: source=`cache`, returned=`50`, available=`100`, meets_100=`False`, license=`CC-BY-4.0`

## 3. Ghi Chú & Khuyến Nghị

- Các bộ dữ liệu chưa đạt tối thiểu 100 mẫu: asr.
- QED trong Context có license research-only; cần ghi rõ khi công bố kết quả.
- Nếu mô hình chưa nạp weights, chạy `python backend/scripts/download_models.py` để bổ sung weights.
- Xem chi tiết từng câu kiểm thử tại: `asr.json`.