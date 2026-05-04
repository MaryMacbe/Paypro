# 校园二手交易平台数据库系统

运行：

```powershell
pip install -r requirements.txt
python app.py
```

默认访问：`http://127.0.0.1:5000`

主要入口：

- `http://127.0.0.1:5000/`：系统入口（前后台分流）
- `http://127.0.0.1:5000/app/login`：前台登录
- `http://127.0.0.1:5000/app/register`：前台注册
- `http://127.0.0.1:5000/app/buyer`：前台买家页（登录后）
- `http://127.0.0.1:5000/app/seller`：前台卖家页（登录后）
- `http://127.0.0.1:5000/admin`：后台管理页

文档：

- 使用说明：`docs/使用说明.md`
- 维护说明：`docs/维护说明.md`
