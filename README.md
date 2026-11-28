# 口播精剪 · Koubo Finecut

把真人中文口播剪成适合手机观看的短片。先删重、保住原意，再以定稿人声同步实拍、人物圆窗、重点标题和字幕。默认保调 1.1 倍速，用户当次要求优先。

把本仓库的 `skills/koubo-finecut` 文件夹完整复制到 Codex 的用户技能目录 `~/.codex/skills/`。打开新对话，附上原视频，输入：

> 用 $koubo-finecut 把这条口播精简成片，直接交付 MP4 和字幕。

也可说「先给我只删重复的原速版」「用这个参考片的字幕」「为定稿做五张 3:4 封面」。转写、选段、选材和视觉判断由使用技能的剪辑代理完成。附带的 Python 工具从已审定的秒数剪辑表生成原声母版和同步字幕，不含语音识别模型。画面设计与最终合成步骤见 [技能入口](skills/koubo-finecut/SKILL.md)，试跑方法见 [母版工具说明](skills/koubo-finecut/references/timeline.md)。
