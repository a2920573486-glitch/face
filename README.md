# Human Check

基于 Python 的本地学校签到人脸识别系统原型。当前版本已经接入第一批真实签到、活体、筛选导出与陌生人补库能力：

- `photos` 目录批量建库
- 学号 / 姓名自动解析
- 班级字段管理
- 人员页直接编辑班级
- InsightFace 人脸检测与特征提取
- 本地人脸特征库重建
- 浏览器摄像头签到
- 单张图片识别测试
- 同日重复签到拦截
- 左右转头活体检测第一版
- 签到名单 / 未签到统计
- 按班级 / 日期筛选导出 Excel
- 陌生人一键转录入到人员库
- 识别日志与陌生人抓拍落库
- 炫酷科技风控制台界面

## 当前技术栈

- Python
- FastAPI
- SQLite + SQLAlchemy
- Jinja2 模板页面
- InsightFace
- ONNX Runtime GPU
- OpenCV
- OpenPyXL

## 目录结构

- `photos/`：已有学生照片
- `data/app.db`：本地数据库
- `data/snapshots/`：识别抓拍
- `data/unknown/`：陌生人抓拍
- `data/embeddings/`：每位学生的人脸特征文件
- `data/exports/`：导出的 Excel 签到表
- `app/`：主程序代码

## 启动方式

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

浏览器打开：`http://127.0.0.1:8000`

## 当前推荐操作流程

### 1. 导入学生档案
点击首页的“导入 photos 人员”，系统会：
- 扫描图片
- 从文件名解析学号与姓名
- 默认写入 `默认班级`
- 按学号去重写入数据库

### 2. 人员管理里维护班级
进入“人员管理”页后，可以直接在表格中修改班级并点击“保存班级”。
这会直接影响：
- 首页按班级筛选
- 按班级导出 Excel
- 后续班级签到统计

### 3. 生成真实人脸特征库
点击“生成人脸特征库”，系统会：
- 使用 InsightFace 检测照片中的主人脸
- 提取归一化 embedding
- 保存到 `data/embeddings/`
- 将路径记录到数据库

### 4. 启动摄像头签到
点击“启动摄像头签到”，浏览器会请求摄像头权限。
系统会持续识别人脸，但识别到你后不会立即签到，而是先进入动作活体流程。

### 5. 活体检测规则
第一版活体流程为：
- 第一步：识别出你是谁
- 第二步：提示你向左转头
- 第三步：提示你向右转头
- 第四步：动作完成后，才正式提交签到

### 6. 按班级 / 日期筛选查看与导出
首页支持：
- 选择日期
- 选择班级
- 查看该筛选条件下的已签到 / 未签到名单
- 导出对应 Excel 报表

### 7. 陌生人一键转录入
在“批量导入”页面，陌生人抓拍记录支持直接填写：
- 学号
- 姓名
- 班级

然后一键转录入到 `persons` 表，并自动尝试提取 embedding。

## 当前已开放接口

- `POST /api/import/photos`：导入 `photos` 中的学生
- `PATCH /api/persons/{person_id}/class`：修改人员班级
- `POST /api/face-registry/rebuild`：重建人脸特征库
- `GET /api/face-registry/summary`：查看特征库状态
- `GET /api/attendance/classes`：获取班级列表
- `GET /api/attendance/roster`：按班级 / 日期获取签到名单
- `GET /api/attendance/export`：按班级 / 日期导出 Excel
- `POST /api/unknown/{unknown_id}/convert`：陌生人转录入人员库
- `POST /api/recognize/image`：上传图片做识别
- `POST /api/recognize/webcam`：提交摄像头帧做预识别或签到
- `GET /api/persons`：查询人员
- `GET /api/logs`：查询日志

## 注意事项

### 1. 班级字段
历史数据会自动补成 `默认班级`。如果你修改了班级，首页筛选和导出会立即使用新班级。

### 2. 陌生人转录入
如果陌生人截图里人脸不清晰，自动提取 embedding 可能失败，此时接口会返回错误，建议换更清晰的抓拍再录入。

### 3. 浏览器权限
摄像头签到需要浏览器允许访问摄像头。首次点击“启动摄像头”时，请在浏览器中点允许。

## 说明

当前版本已经进入“可本机摄像头 + 动作活体 + 班级维护 + 班级/日期筛选导出 + 陌生人回补入库”的阶段，已经非常接近可演示、可交付的学校签到系统原型。
