# GNM-Houdini

在 Houdini 中选择视频、框选要跟踪的人脸，用 [Google GNM](https://github.com/google/GNM) 提取表情和头部动作，再用 Houdini 关键帧编辑眨眼、嘴角、下颌和视线。视频处理在本机完成，生成的捕捉参数可以在不同 GNM 角色之间复用。

## 演示视频

![GNM 面捕防抖对比，左侧为原始捕捉，右侧为防抖效果](demo/演示/GNM_Comparison.gif)

[下载 MP4 演示视频](https://github.com/xiaotaozi2001/GNM-Houdini/raw/refs/heads/main/demo/%E6%BC%94%E7%A4%BA/GNM_Comparison.mp4)

<details>
<summary>查看 100% 和 50% 防抖强度对比</summary>

![左侧为 100% 防抖，右侧为 50% 防抖](demo/演示/GNM_Strength.gif)

[下载 MP4 防抖强度对比视频](https://github.com/xiaotaozi2001/GNM-Houdini/raw/refs/heads/main/demo/%E6%BC%94%E7%A4%BA/GNM_Strength.mp4)

</details>

[下载项目 ZIP](https://github.com/xiaotaozi2001/GNM-Houdini/archive/refs/heads/main.zip) 并解压，在 Houdini 中打开[演示目录](demo/演示/)里的 `GNM_Adjustable.hip`。选中 `/obj/gnm_face`，在 **GNM Face** 页拖动「防抖强度 (%)」。`GNM_Stabilized.hip` 展示完整平滑效果。两个场景共用 `head/rig.npz`，请保留目录结构。动画共 137 帧，24 FPS。

## 快速开始

已验证环境为 Windows、PowerShell 7、Python 3.12、[uv](https://docs.astral.sh/uv/) 和 Houdini 22.0.508 商业版。使用视频解码和测试工具时请将 FFmpeg 与 FFprobe 加入 PATH。下列命令从仓库根目录运行。

1. 安装依赖并下载约 2.1 GB 的模型。安装脚本会校验固定版本的 GNM 源码与模型文件。将 Python 路径替换成本机 3.12 解释器的路径。

   ```powershell
   .\setup.ps1 -Python 'C:\Python312\python.exe'
   ```

2. 使用仓库中的[合成人像示例参数](demo/capture.npz)生成可编辑的头部场景。这一步可以直接检查安装、网格生成与 Houdini 集成，无需等待视频拟合。

   ```powershell
   .\animate.ps1 -Capture '.\demo\capture.npz' -Output '.\shots\demo' -Target head -Fps 30
   ```

3. 在 Houdini 中打开 `shots/demo/GNM_Face.hip`，选中 `/obj/gnm_face`，在 **GNM Face** 参数页编辑动画。选择 `/obj/FACE_CAMERA` 可查看脸部近景。动画网格输出为 `/obj/gnm_face/OUT_FACE`。

每次生成都需要新的输出目录。生成的 HIP 引用同目录中的角色子目录，例如 `head/rig.npz`。移动工程时请一并保留它们。已有 HIP 可独立播放，重新捕捉视频需要本项目和推理环境。

## 调整面捕抖动

在新建角色的 `/obj/gnm_face` 参数页中打开 **GNM Face**。勾选「启用防抖」，拖动下方的「防抖强度 (%)」。默认 50%，调低可以保留更多动作细节。这个参数可以打关键帧，例如转头时降低强度，停顿时提高强度。「防抖设置」中的四个时间值单位为毫秒，数值越大，动作越平缓。单项设为 0 即可关闭该项平滑。

| 参数 | 默认值 | 调整效果 |
| --- | ---: | --- |
| 防抖强度 (%) | 50 | 混合原始姿态和各分区平滑后的姿态。0% 关闭时间平滑，100% 应用全部平滑。头部跟随与手动修正独立生效 |
| 头部跟随 | 1 | 降低可减小转头与点头幅度。设为 0 固定为中性朝向，继续播放表情和视线 |
| 头颈平滑 | 75 ms | 分别平滑颈部和头部的整体朝向，减少头颈相互补偿产生的位移 |
| 眼球平滑 | 55 ms | 减少左右眼视线来回跳动 |
| 眼周平滑 | 32 ms | 平滑眼睑和眉毛，眨眼时优先参考开合程度接近的帧 |
| 口型平滑 | 27 ms | 平滑下半脸、下颌和舌头。发音动作变弱时可降低此项 |

防抖使用捕捉的实际时间戳对前后帧加权，手调关键帧在平滑之后叠加。「修正权重」仅控制手动修改。完全还原原始表演时，关闭「启用防抖」并将「修正权重」设为 0。旧 HIP 内嵌各自版本的变形代码。要为旧捕捉创建带防抖的角色，可重新启动 Houdini，运行 `ImportVideo.py` 选择已有 `capture.npz`，无需重新分析视频。

## 在 Houdini 里导入视频

在 Houdini 中通过 **File → Run Script…** 运行 [ImportVideo.py](ImportVideo.py)。已经创建过角色时，也可以选择 `/obj/gnm_face`，在 **GNM Face** 参数页顶部点击 **导入视频…**。

1. 点击「选择视频…」或将本地视频拖进窗口。支持 MP4、MOV、MKV、AVI、WebM 和 M4V。选取已有的 `capture.npz` 可直接换角色。
2. 在首帧预览中按住左键拖动，框住目标人物的整张脸。绿色选框可以重新绘制。右键或点击「恢复自动选择」清除选框。每次处理一个人，未框选时自动选择。切换素材会清除选框，已有捕捉文件中的人物固定。
3. 选择演员头部、模板头部或全身角色，填写起始帧和处理帧数。帧数为 0 时处理整段视频。保存位置默认是仓库下的 `shots/`，每次任务使用单独的目录和日志。
4. 点击「开始面捕」。处理期间可以继续使用 Houdini，也可以取消任务。关闭窗口后可以从原入口重新打开查看进度。视频在本机处理。
5. 完成后点击「导入当前场景」。工具会创建独立的 Geometry 对象，沿用场景帧率。在已有角色上打开窗口时，可取消勾选「导入时隐藏当前 GNM 角色」以同时显示两个角色。请保存当前 HIP，保留结果目录。

手动框选只指定首帧位置，后续由关键点跟踪目标移动。手动模式允许短时运动模糊引起的关键点不确定度升高，同时检查跟踪框置信度与相邻帧重叠程度。置信度过低、跟踪丢失或位置跳变时停止处理。多人交叉或长时间遮挡仍可能造成误跟踪。新捕捉中的 `tracked_boxes` 保存逐帧人脸框，手动模式另外保存 `face_box`。坐标按旋转校正后的原始视频像素记录，顺序为左、上、右、下。

导入功能使用本机的项目代码、独立 Python 3.12 环境和模型。项目移动后，在新位置运行 `ImportVideo.py`。只有播放和手动编辑已有角色时，可以仅保留 HIP 和角色目录。

## 手动修改表情

在「眼睑与视线」中调整 `Eyes Closed L` 和 `Eyes Closed R`，在「嘴唇与嘴角」中调整 `Lip Corner Puller L` 和 `Lip Corner Puller R`。左右方向以演员自身为准。

要局部修改口型，在「下颌与舌头」中找到 `Jaw Drop`。在修改区间前后将偏移设为 0 并添加关键帧，在中间帧设置所需偏移并添加关键帧。打开 Animation Editor 可调整曲线。

## 命令行批处理

将视频路径改为自己的单人连续镜头，输出目录必须尚未创建。

```powershell
.\animate.ps1 -Video 'D:\shots\face.mp4' -Output '.\shots\take01' -Target head -Fps 30
```

输出目录中包含可直接打开的 `GNM_Face.hip`、可复用的 `capture.npz` 和目标角色目录。增加 `-MaxFrames 20` 可限制处理源视频的前 20 帧。用 `-StartFrame 101` 指定 Houdini 起始帧。`-Fps` 控制场景帧率，默认 24，播放速度按视频的实际时间戳计算。

复用已有表演生成全身角色时，直接指定捕捉文件。

```powershell
.\animate.ps1 -Capture '.\shots\take01\capture.npz' -Output '.\shots\take01_body' -Target body -Fps 30
```

| Target | 脸型与姿态 |
| --- | --- |
| `head` | 从整段视频拟合一套头部外形 |
| `template` | 使用 GNM Head 中性模板外形 |
| `body` | 使用 GNM Body 模板外形，仅驱动颈部、头部、眼球和表情。Body 的外形参数与 Head 定义不同 |

所有角色提供 60 个可加关键帧的表情偏移和左右眼各两个角度。原始 383 维表情完整保存在角色文件中。68 个 OpenXR 参考通道里有 8 个视线方向，实际视线由双眼关节控制。网格附带 UDIM UV 和 15 个点组，便于选择眼球、嘴唇、牙齿和舌头。皮肤材质、头发和身体动作需要单独制作。

## 环境和故障定位

- 重新安装需要 Windows、PowerShell 7、Python 3.12、uv、Houdini 22.0.508 商业许可。测试工具需能在 PATH 中找到 FFmpeg 和 FFprobe。执行 `.\setup.ps1 -Python C:\Python312\python.exe`。脚本校验 Google GNM 源码并安装 [依赖](requirements.txt)，再下载及校验约 2.1 GB 模型。模型下载中断后可再运行同一命令。
- 环境和模型分别放在仓库上一级目录中的 `.agent_tmp/gnm_venv` 与 `.agent_tmp/gnm_models`。清理项目临时目录后，运行安装脚本可重建。已完成的 HIP 和角色目录仍可独立播放。
- 推理使用本地进程，按原始分辨率读入整个选定片段。长视频建议按连续镜头裁剪，避免高内存占用。跟踪器以当前帧前后各 6 帧为参考，逐帧检测关键点。遇到无法定位人脸的帧时，日志列出所有相关帧段，从第 1 帧开始计数。请检查这些位置的遮挡、出画或切镜。若捕捉已完成，使用 `-Capture` 复用结果，不必再次运行视频推理。
- 默认 hython 路径为 `C:\Program Files\Side Effects Software\Houdini 22.0.508\bin\hython.exe`，可用 `-Hython` 指定本机安装位置。

## 验证记录

样片为 Google LLC（GNM Team）随 [GNM 源码](https://github.com/google/GNM/tree/aa3c1150a8b0ab75304cd8784a840accb5a47f0c/gnm/prediction/fitter/sample_data) 发布的合成人像 `video/set_01/clip_01.mp4`。示例使用前 20 帧，384 × 480，10 FPS，源时间戳 0 至 1.9 秒。仓库中的 `demo/capture.npz` 是用 GNM v4 从该样片拟合的参数。示例素材由 Google LLC（GNM Team）以 Apache 2.0 许可发布。[上游许可](demo/GNM-LICENSE.txt)。

- 本机完整视频拟合和 Head 生成耗时约 512 秒。另一次用前 4 帧从视频创建模板头部 HIP，起始帧 101，中文输出路径，30 FPS。实际时间随帧数和硬件变化。
- 12 项 Python 测试通过。逐帧对照官方模型，三种目标的最大顶点偏差小于 0.0005 毫米。该指标衡量同参数下的数值一致性。TensorFlow 对上游使用的 Lite 解释器给出了弃用提醒。
- 独立 hython 进程验证了逐帧顶点、UV、点组、法线方向、端点、两实例独立、关键帧、修正权重和 HIP 保存重载。未检查视口截图、渲染效果或真人素材的还原精度。

完成快速开始后，从仓库根目录运行以下命令。移除 `GNM_CAPTURE_FILE` 环境变量后，pytest 会重新拟合官方样片前四帧。

```powershell
$env:PYTHONPATH = (Resolve-Path .).Path
$env:GNM_CACHE_DIR = (Resolve-Path ..\.agent_tmp\gnm_models).Path
$env:GNM_CAPTURE_FILE = (Resolve-Path .\demo\capture.npz).Path
$base = Join-Path ..\.agent_tmp ([guid]::NewGuid().ToString())
& ..\.agent_tmp\gnm_venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --basetemp=$base .\tests
$hy = 'C:\Program Files\Side Effects Software\Houdini 22.0.508\bin\hython.exe'
$testHip = Join-Path ..\.agent_tmp "$([guid]::NewGuid()).hip"
& $hy .\scripts\verify_scene.py .\shots\demo\GNM_Face.hip --save-test $testHip
& $hy .\scripts\verify_scene.py $testHip --reload-test
```

单独检查一段视频的所有帧时，可在以上环境中运行以下命令。它只执行人脸跟踪和关键点检测，不写入角色或修改场景。

```powershell
& ..\.agent_tmp\gnm_venv\Scripts\python.exe -m pytest -q -s -p no:cacheprovider tests/test_capture.py::test_continuous_tracking --tracking-video 'D:\shots\face.mp4'
```
