# Báo Cáo Đánh Giá Hệ Thống (Benchmark Evaluation Report)

- **Thời gian chạy**: `2026-12-03T18:07:39.850548`
- **Môi trường**: Linux / Multimodal Translation System

## 1. Bảng Tổng Hợp Chỉ Số

| Module | Chỉ Số (Metric) | Kết Quả | Trạng Thái |
| :--- | :--- | :--- | :--- |
| **TranslateGemma (MT)** | - | - | N/A |
| **Context Presets** | - | - | N/A |
| **PhoASR (Speech)** | - | - | N/A |
| **Edge-TTS (Speech)** | Tỷ lệ tổng hợp thành công | **100.0%** | Hoàn tất |
| | Độ trễ trung bình | **884.4 ms** | Hoàn tất |
| | Real-Time Factor (RTF) | **0.163x** | Hoàn tất |
| | Round-trip WER (PhoASR) | **N/A** | Hoàn tất |

## 2. Nguồn Dữ Liệu

- **tts**: source=`cache`, returned=`10`, available=`851`, meets_100=`False`, license=`CC-BY-4.0`

## 3. Ghi Chú & Khuyến Nghị

- Các bộ dữ liệu chưa đạt tối thiểu 100 mẫu: tts.
- TTS không chạy round-trip PhoASR; chỉ đo tổng hợp, latency và RTF.
- QED trong Context có license research-only; cần ghi rõ khi công bố kết quả.
- Nếu mô hình chưa nạp weights, chạy `python backend/scripts/download_models.py` để bổ sung weights.
- Xem chi tiết từng câu kiểm thử tại: `tts.json`.