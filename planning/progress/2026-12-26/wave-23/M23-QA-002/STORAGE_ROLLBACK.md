# S10　存储回退演练

在本地 `develop@b35d638` 上叠加第一批工作区，三个 Python 进程依次用旧版、当前工作区、旧版仓储读写同一份临时 SQLite。仅从本地 Git 读取旧 Python 文件，不切换分支，不接触用户数据库。实测退出码 0。

```text
stage 1 schema 8 rows 1 manual_revision 2 OK
stage 2 schema 8 rows 2 manual_revision 2 OK
stage 3 schema 8 rows 2 manual_revision 2 OK
```

本项覆盖旧版问答、本地提示、空模型字段、人工编辑和版本号。未启动桌面端，不代表新旧安装包或新旧客户端配对已通过。以下为仓库根目录 PowerShell 复现命令。执行前 `tools/eval/out` 已存在，HEAD 是上述本地起点。

```powershell
[Console]::OutputEncoding=[Text.Encoding]::UTF8
$OutputEncoding=[Text.Encoding]::UTF8
@'
import io, zipfile, tempfile, pathlib, subprocess, sys
work = pathlib.Path.cwd()
base = "b35d638"
assert subprocess.check_output(["git", "rev-parse", "--short=7", "HEAD"], text=True).strip() == base
child = """
import sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from app.storage.database import Database, SCHEMA_VERSION
from app.storage.meeting_repo import MeetingRepository
from app.storage.explain_repo import ExplainRepository
from app.storage.v1enh_repo import V1EnhRepository
import app.storage.database as module
assert Path(module.__file__).resolve().is_relative_to(Path(sys.argv[1]).resolve())
assert SCHEMA_VERSION == 8
db = Database(Path(sys.argv[2]))
db.initialize()
meet, qa, summary = MeetingRepository(db), ExplainRepository(db), V1EnhRepository(db)
stage = int(sys.argv[3])
def write(id,provider,model,text):
    kwargs=dict(ask_id=id,model=model,provider=provider,is_mock=True)
    qa.create_qa(meeting_id='m',segment_id=None,selected_text=None,question='question',**kwargs)
    qa.complete_qa(answer_md=text,citations=[],**kwargs)
if stage == 1:
    meet.create_meeting(meeting_id='m',title='synthetic',kb_ids=[],source_mode='live')
    write('old','mock','model','old text')
    summary.upsert_summary(meeting_id='m',content_md='initial',provider='mock',model='model',is_mock=True,used_map_reduce=False)
    summary.update_summary_content('m','manual text')
if stage == 2:
    write('new','local_rule','','知识库中未找到相关内容')
rows = {q.ask_id:q for q in qa.list_qas('m')}
assert rows['old'].answer_md == 'old text' and rows['old'].status == 'done'
if stage > 1:
    q = rows['new']
    assert q.answer_md == '知识库中未找到相关内容' and q.status == 'done' and not q.citations and q.provider == 'local_rule' and q.model == ''
assert summary.get_summary('m').content_md == 'manual text' and summary.get_summary('m').revision == 2
print('stage', stage, 'schema', SCHEMA_VERSION, 'rows',len(rows),'manual_revision',summary.get_summary('m').revision, 'OK')
"""
with tempfile.TemporaryDirectory(dir=work / 'tools/eval/out') as d:
    tmp = pathlib.Path(d)
    archive = subprocess.check_output(['git','archive','--format=zip',base,'backend/app'])
    with zipfile.ZipFile(io.BytesIO(archive)) as z:
        for file in z.namelist():
            if file.endswith('.py') and file.startswith('backend/app/'):
                assert (tmp/file).resolve().is_relative_to(tmp)
                z.extract(file, tmp)
    for i,p in enumerate([tmp,work,tmp],1):
        subprocess.run([sys.executable,'-I','-B','-X','utf8','-c', child,str(p/'backend'),str(tmp/'synthetic.db'),str(i)], check=True)
'@ | .\backend\.venv\Scripts\python.exe -B -X utf8 -
```
