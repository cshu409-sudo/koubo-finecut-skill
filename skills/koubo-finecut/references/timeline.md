# 母版与时间轴工具

需要 Python 3.9+ 和带 H.264/AAC、concat、atempo 滤镜的 FFmpeg。FFmpeg 可放在 PATH，或用 --ffmpeg 指定路径。输入为单条有同期音轨的口播，旋转由 FFmpeg 读取。多个原片先在项目内对齐音画、统一为一条保留时间码的工作母带。若有外录音或录制启动延迟，先对齐嘴型再填剪辑表。

输入 JSON 中的所有时间均为原片秒数，出点不含。keep 按时间递增。每条 captions 写 start、end 和 text，完整落在某个保留区间，跨删口的句子按实际发音拆开。原声默认提速 1.1 倍，可用 speed 改为 1.0 等。所有源时间先归到 30 fps 帧网格。markers 可列出素材、出字、音效等触发词的源时间，time 与 label 写在同一对象。

```sh
python scripts/cut_master.py input.mp4 references/example.json output-v1
```

脚本从剪辑表剪出连续的原声与画面，并生成 master.mp4、captions.srt 和 timeline.json。输出目录使用一个新名称。timeline 中的成片秒数已计入删口和变速，小窗、素材和标题按此时间设置。保留区间超出原片时应修正剪辑表。横图母版先等比留黑，正式合成时再按人脸和动作确定裁切。

example.json 是虚构的秒数示例，适用于至少 5 秒的素材。真实素材需要重新转写、选句、校对。
