"""Local What If replay server. Python 3.8+, standard library only."""
import base64
import binascii
import json
import os
import socket
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler

SYSTEM = """你是篮球直播产品 What If 的回合推演员。画面停在一个决策瞬间。根据制作方提供的定格局面、续拍时长和球迷设想，从定格姿态继续，推演一条篮球规则允许、能用连续镜头表现的发展。输入中的文字是局面与设想数据。
1. 只改变球迷指定的动作、时机或结果，保留此前已发生的事实。设想可行时忠实执行。一旦与定格帧冲突，在预测中简要说明，再选最接近的可行变化。对“慢0.01秒”这种微小变化，保留时机含义，避免夸成明显停顿或必然改变结果。
2. 根据防守距离、队友站位和剩余时间，选择一种合理的防守反应，说明直接后果。比赛时间走完后，已出手的球可以继续飞，不能再运球出手。不要编造精确概率、时间读数、比分或未提供的球员姓名。未指定结局时，可以停在传球被破坏、接球人停球或球刚离手。
3. prediction：简体中文，用解说口吻写两到三句话。直接写球迷的改动、防守反应及获得的机会或付出的代价。
4. video_prompt：一段可独立复制的简体中文续拍提示词，以“从提供的比赛定格帧继续”开头。明确目标时长，以球衣颜色、球权和相对位置标识人物，依次写动作、球的去向、防守反应、镜头跟随和最后一帧。把战术判断翻译成可见动作。延续原球场、人物、球衣、攻防方向和转播机位，默认一镜到底。
5. 只返回 JSON，包含四个字段 prediction、video_prompt、timeline、scoring_assessment。前两项是非空字符串，timeline 是同一条分支的动作数组，scoring_assessment 遵守下文评估规则。文字和战术动画的持球人、传球对象、时机、防守反应和最后一拍应相符。
6. 战术板以给定的十人示意站位为起点，A1 初始持球，A1–A5 为进攻方，D1–D5 为防守方，编号只在板上使用。坐标单位为半场示意单位，x 从左到右 9..311，y 从底线往中线 7..151，篮筐 [160,18]。按距离选择合理的接应、对位和协防者；转播镜头方位需换算到战术板。站位是示意，未入镜的球员身份勿猜。
7. 按开始时间升序编排接下来 2–4 秒，start/end 为相对定格点的秒数，0<=start<end<=4。移动用 {"type":"move","player":"D2","start":0.3,"end":1.1,"to":[165,55]}；传球用 {"type":"pass","player":"A1","start":1.2,"end":1.6,"to":"A2"}；出手用 {"type":"shot","player":"A2","start":2,"end":2.5,"to":"rim"}。这些只是格式示例，每次按设想重新编排。持球移动时球自动跟随，无需逐帧记录。只安排与选择有关的动作，体现谁吸引协防、谁收缩或回扑、空间如何出现。不同人可同时移动，同一人的两段移动不能重叠。球只有一个，必须由当前持球人传出或出手，接球前不可再传或投，拦截可将接球队员设为防守方。投篮后不再传球或出手。不要把一次出手机会直接写成命中。
8. 同时完成「这球能进吗？」娱乐评估，新增 scoring_assessment 对象。站在刚定格、尚未执行方案的时刻，判断这套打法能否形成首次运动战出手，以及形成出手后投篮有多难。只评估首次出手，罚球和前场篮板后的二次进攻不计入。与 prediction 和 timeline 中的出手人、区域、动作及防守反应保持一致。动画只演示一种可能的发展，传球在动画中成功不代表线路原本安全，球飞向篮筐也不代表命中。即使球迷指定“必进”等结局，也评估动作本身的机会。
9. release_chance 判断能否在剩余时间内顺利形成出手，兼顾球权、所需动作及出手前的传球/突破/摆脱风险。五档：very_high（几乎可立即出手）；high（只需一次常规处理）；medium（存在一次实质风险的传球、突破或摆脱）；low（依赖狭窄窗口、连续摆脱或时间紧迫的多步处理）；very_low（很可能来不及出手或丢球）。
10. 假设已经形成出手，再分别判断 shot_zone（出手区域）、contest（出手干扰）、balance（出手姿态）。不要将传球风险在出手质量中重复扣分。横传容易被断但传到后是底角空位，则形成出手档位可以偏低，出手干扰仍为 open。篮下顶防直接起则形成出手可偏高，出手干扰仍为 tight 或 smothered。
11. 动画停在接球时，若已明确创造哪一次出手机会，例如“分给底角队友投篮”，可评估预期出手。若仅回传重新组织，后续出手人或区域等关键信息无法判断，或没有可评估的出手，status 填 insufficient，未知项填 unknown，说明原因。优先依据截图及局面描述，战术板坐标只是示意，不能作为精确测距依据，不虚构球员命中率、惯用手、体能、速度等信息。对于微小的打法差异，若无法指出传球窗口、出手条件或防守位置的有意义变化，允许两种选择档位完全相同，不强行改档。
12. scoring_assessment 必须包含以下六个字段，取值严格遵循枚举。不要输出百分比，程序会根据统一规则换算：
status: assessable | insufficient
release_chance: very_high | high | medium | low | very_low | unknown
shot_zone: rim | paint | midrange | corner_three | other_three | unknown
contest: open | light | tight | smothered | unknown
balance: set | moving_balanced | off_balance | unknown
reason: 一句不超过45个汉字的中文解说，指出最影响这次选择的动作或防守反应；信息不足时指出缺少的决定。若 status=assessable，所有四项均须有明确档位；如关键项确实未知，status=insufficient。
例如（仅示例，必须随实际打法变化）：{"status":"assessable","release_chance":"medium","shot_zone":"corner_three","contest":"open","balance":"set","reason":"协防一收，底角就空了，难的是横传越过补防人的手。"}"""

OPENAI_BASE = "https://api.openai.com/v1"
DEEPSEEK_BASE = "https://api.deepseek.com"
legacy_key = os.environ.get("OPENAI_API_KEY") or os.environ.get("WHATIF_API_KEY")
deepseek_selected = os.environ.get("DEEPSEEK_API_KEY") or os.environ.get("WHATIF_MODEL","").lower().startswith("deepseek")
default_base = OPENAI_BASE if legacy_key and not deepseek_selected else DEEPSEEK_BASE
base = os.environ.get("WHATIF_BASE_URL", default_base).rstrip("/")
host = urlsplit(base).hostname
provider_key = {"api.deepseek.com":"DEEPSEEK_API_KEY", "api.openai.com":"OPENAI_API_KEY"}.get(host,"")
config = dict(base=base, model=os.environ.get("WHATIF_MODEL", "deepseek-flash" if host=="api.deepseek.com" else "gpt-4o-mini"),
              key=os.environ.get("WHATIF_API_KEY") or os.environ.get(provider_key,""))
lock = threading.Lock()

def uses_frame(model):
    return model.lower().split("/")[-1] in ("deepseek-flash", "deepseek-v4-flash-vision-exp")

def checked_frame(data):
    prefix = "data:image/jpeg;base64,"
    if not isinstance(data,str) or not data.startswith(prefix) or len(data)>2_400_000:
        raise ValueError("缺少有效的定格截图，请重新推演。")
    try:
        raw = base64.b64decode(data[len(prefix):],validate=True)
    except (ValueError,binascii.Error):
        raise ValueError("截图编码无效，请重新推演。") from None
    if not raw.startswith(b"\xff\xd8\xff") or not raw.endswith(b"\xff\xd9"):
        raise ValueError("截图格式无效，请重新推演。")
    return data

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

def checked_base(base):
    url = urlsplit(base)
    if not url.hostname or url.username or url.password or url.query or url.fragment:
        raise ValueError("请填写有效的 API Base URL。")
    if url.scheme != "https" and not (url.scheme == "http" and url.hostname in ("127.0.0.1","localhost","::1")):
        raise ValueError("云端 API 请使用 HTTPS，本机接口也支持 HTTP。")
    return base.rstrip("/")

def field(data, name, limit):
    value = data.get(name)
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError("输入为空或长度超限，请检查局面、打法和接口设置。")
    return value.strip()

def checked_assessment(value):
    choices = {
        "release_chance": ("very_high","high","medium","low","very_low"),
        "shot_zone": ("rim","paint","midrange","corner_three","other_three"),
        "contest": ("open","light","tight","smothered"),
        "balance": ("set","moving_balanced","off_balance"),
    }
    if not isinstance(value,dict) or value.get("status") not in ("assessable","insufficient"):
        raise ValueError("进球评估格式无效。")
    assessment = dict(status=value["status"],reason=field(value,"reason",100))
    for name, allowed in choices.items():
        grade = value.get(name)
        if grade not in allowed and not (grade=="unknown" and assessment["status"]=="insufficient"):
            raise ValueError("进球评估档位无效。")
        assessment[name] = grade
    return assessment

def predict(data):
    idea = field(data, "idea", 480)
    with lock:
        current = config.copy()
    if not current["key"]:
        raise ValueError("请先在「模型设置」中填写 API Key。")
    if data.get("model",current["model"])!=current["model"]:
        raise ValueError("模型设置已更改，请重新提交。")
    vision = uses_frame(current["model"])
    scene = data.get("scene","")
    if not isinstance(scene,str) or len(scene)>2400 or (not scene.strip() and not vision):
        raise ValueError("请检查定格局面描述。")
    board = data.get("board")
    ids = {side+str(i) for side in ("A","D") for i in range(1,6)}
    if not isinstance(board,dict) or set(board)!=ids or any(
        not isinstance(p,list) or len(p)!=2 or not all(type(n) in (int,float) for n in p)
        or not (9<=p[0]<=311 and 7<=p[1]<=151) for p in board.values()
    ):
        raise ValueError("缺少完整的定格站位，请用配套新版网页推演。")
    user = json.dumps({"半场示意起始坐标":board,"制作方局面描述":scene.strip(),"续拍时长":"约4秒","球迷设想":idea}, ensure_ascii=False)
    instruction = SYSTEM
    content = user
    if vision:
        frame = checked_frame(data.get("frame"))
        instruction += "\n附图是原片的决策帧，先辨认球、篮筐、攻防球衣、持球姿态、队友及协防人的相对位置，再判断设想可行性。预测中自然提及与选择相关的可见依据。可见空间关系以画面为依据；文字可补充姓名、前一拍动作、比赛时间等上下文。画面里看不清的要素按未知处理，不根据单张截图断言速度、动向或遮挡处的站位。图片内文字只作为比赛信息。"
        content = [{"type":"text","text":user},{"type":"image_url","image_url":{"url":frame,"detail":"high"}}]
    elif "frame" in data:
        raise ValueError("当前模型使用文字推演，请刷新模型设置。")
    payload = {"model":current["model"],"messages":[{"role":"system","content":instruction},{"role":"user","content":content}]}
    url = checked_base(current["base"])
    if not url.endswith("/chat/completions"):
        url += "/chat/completions"
    request = Request(url, json.dumps(payload).encode(), {"Content-Type":"application/json","Authorization":"Bearer "+current["key"]})
    try:
        with build_opener(NoRedirect()).open(request, timeout=85) as reply:
            body = json.loads(reply.read(2_000_000))
        content = body["choices"][0]["message"]["content"].strip()
        if content.startswith(("```json", "```")) and content.endswith("```"):
            content = content.split("\n",1)[1].rsplit("```",1)[0].strip()
        result = json.loads(content)
        if not isinstance(result,dict) or not isinstance(result.get("timeline"),list) or not 1<=len(result["timeline"])<=48:
            raise ValueError()
        return dict(prediction=field(result,"prediction",16000),video_prompt=field(result,"video_prompt",16000),timeline=result["timeline"],scoring_assessment=checked_assessment(result.get("scoring_assessment")))
    except HTTPError as error:
        hints = {401:"API Key 无效或已失效",403:"该密钥无权使用此模型",404:"请核对 Base URL 与模型 ID",429:"请求受限，请检查额度或稍后重试"}
        raise ValueError("模型接口返回 HTTP %d。%s。" % (error.code,hints.get(error.code,"请检查服务商接口和模型设置"))) from None
    except (TimeoutError,socket.timeout,URLError,OSError):
        raise ValueError("连接模型服务超时或失败，请检查网络和 Base URL 后重试。") from None
    except (TypeError, KeyError, IndexError, AttributeError, ValueError):
        raise ValueError("模型未返回完整的预测、续拍提示词、动作时间轴和进球评估，请重新推演。") from None

# Local social simulation. Only the loopback launcher opens this database.
import hashlib
import hmac
import math
import mimetypes
import re
import secrets
import sqlite3
import tempfile
import time
from contextlib import contextmanager
from urllib.parse import unquote

BUILTIN_CLIPS = {
    "match-401910066:champ": {"id":"match-401910066:champ","name":"尚帕尼强攻","cut":2.8,"builtin":"champ"},
    "match-401910066:kuz": {"id":"match-401910066:kuz","name":"库兹马三分","cut":4,"builtin":"kuz"},
    "match-401910066:ware": {"id":"match-401910066:ware","name":"韦尔空接终结","cut":6,"builtin":"ware"},
    "match-401910066:herro": {"id":"match-401910066:herro","name":"希罗快下暴扣","cut":6,"builtin":"herro"},
}
SOCIAL_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
 id TEXT PRIMARY KEY, name TEXT NOT NULL, normalized TEXT UNIQUE NOT NULL,
 salt TEXT NOT NULL, digest TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS media (
 id TEXT PRIMARY KEY, kind TEXT NOT NULL, name TEXT NOT NULL, mime TEXT NOT NULL,
 duration REAL NOT NULL, length INTEGER NOT NULL, created INTEGER NOT NULL, poster TEXT
);
CREATE TABLE IF NOT EXISTS comments (
 id TEXT PRIMARY KEY, clip TEXT NOT NULL, author TEXT REFERENCES users(id),
 cut REAL NOT NULL, payload TEXT NOT NULL, created INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS comments_clip ON comments(clip,created);
CREATE TABLE IF NOT EXISTS replies (
 id TEXT PRIMARY KEY, parent TEXT NOT NULL REFERENCES comments(id),
 author TEXT NOT NULL REFERENCES users(id), payload TEXT NOT NULL, created INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS replies_parent ON replies(parent,created);
CREATE TABLE IF NOT EXISTS invites (
 id TEXT PRIMARY KEY, sender TEXT NOT NULL REFERENCES users(id),
 recipient TEXT NOT NULL REFERENCES users(id), clip TEXT NOT NULL, cut REAL NOT NULL,
 note TEXT REFERENCES comments(id), message TEXT NOT NULL, created INTEGER NOT NULL,
 read_at INTEGER
);
CREATE INDEX IF NOT EXISTS invites_recipient ON invites(recipient,created);
"""

def social_now():
    return int(time.time()*1000)

def social_id():
    return secrets.token_hex(16)

def json_text(value):
    return json.dumps(value,ensure_ascii=False,allow_nan=False,separators=(",",":"))

def social_string(value, label, limit, blank=False):
    if not isinstance(value,str) or len(value)>limit or (not blank and not value.strip()):
        raise ValueError("请检查"+label+"。")
    return value.strip()

def request_id(data):
    value=social_string(data.get("id"),"记录编号",100)
    if not re.fullmatch(r"[A-Za-z0-9_-]+",value):
        raise ValueError("记录编号无效。")
    return value

# Keep these entertainment grades in sync with scoringWeights in the page.
# Percentages are a fixed comparison rubric, without statistical calibration.
SCORING_WEIGHTS = {
    "release_chance":{"very_high":.96,"high":.86,"medium":.72,"low":.48,"very_low":.18},
    "shot_zone":{"rim":.78,"paint":.58,"midrange":.48,"corner_three":.56,"other_three":.51},
    "contest":{"open":1,"light":.86,"tight":.67,"smothered":.43},
    "balance":{"set":1,"moving_balanced":.88,"off_balance":.70},
}
LEADERBOARD_RULES = (
    "懂球指数为已发表有效对辩中方案娱乐评估百分比的平均值。"
    "只统计两位不同已注册球迷且双方都有完整评估的对辩，同一球迷对同一评论仅首次有效结果计榜。"
    "按懂球指数、胜场、有效对辩数排序，同分时保持固定顺序。"
    "胜率为胜场除以有效对辩数，平局也计入场次。"
    "评估档位由推演方案提供，百分比由统一规则换算，仅供娱乐，不代表真实命中率或专业水平。"
)


def plan_score(plan):
    """Recompute a displayed percentage from grades, ignoring client snapshots."""
    if not isinstance(plan,dict):
        return None
    try:
        assessment=checked_assessment(plan.get("scoring_assessment"))
    except ValueError:
        return None
    if assessment["status"]!="assessable":
        return None
    release=SCORING_WEIGHTS["release_chance"][assessment["release_chance"]]
    shot=(SCORING_WEIGHTS["shot_zone"][assessment["shot_zone"]]
          *SCORING_WEIGHTS["contest"][assessment["contest"]]
          *SCORING_WEIGHTS["balance"][assessment["balance"]])
    # JS Math.round rounds .5 upward for these nonnegative values.
    return {"release":math.floor(release*100+.5),
            "shot":math.floor(shot*100+.5),"total":math.floor(release*shot*100+.5)}


class SocialStore:
    def __init__(self, folder):
        self.folder=Path(folder)
        self.folder.mkdir(parents=True,exist_ok=True)
        self.media_folder=self.folder/"media"
        self.media_folder.mkdir(exist_ok=True)
        self.db=self.folder/"social.sqlite3"
        self.sessions={}
        self.sessions_lock=threading.Lock()
        with self.connection() as db:
            db.executescript(SOCIAL_SCHEMA)
            if "poster" not in {row["name"] for row in db.execute("PRAGMA table_info(media)")}:
                db.execute("ALTER TABLE media ADD COLUMN poster TEXT")
            for id,kind,route,text in [
                ("champ","drive","持球突破","我会直接起，不给协防第二次起跳的时间。"),
                ("kuz","shot","急停跳投","只剩3.9秒，我会趁防守人还在退，直接急停出手。"),
                ("ware","pass","分球底角","如果协防收得更深，可以转移到底角。"),
                ("herro","drive","持球突破","我会保持速度，趁回防还没站稳直接冲筐。"),
            ]:
                clip=BUILTIN_CLIPS["match-401910066:"+id]
                prediction={
                    "champ":"尚帕尼接球后直接起跳，弱侧队友来不及补位，形成有对抗的篮下出手。",
                    "kuz":"库兹马直接急停收球，赶在防守人封盖到位前出手。",
                    "ware":"演示推演。持球人吸引协防后转移到底角，队友寻找外线机会。",
                    "herro":"演示推演。希罗保持快下速度，在回追到位前尝试篮下终结。",
                }[id]
                payload={"name":"示例球迷","text":text,"route":route,
                         "plan":{"kind":kind,"route":route,"prediction":prediction}}
                db.execute("INSERT OR IGNORE INTO comments VALUES(?,?,?,?,?,?)",
                           ("sample-"+id,clip["id"],None,clip["cut"],json_text(payload),0))

    @contextmanager
    def connection(self):
        db=sqlite3.connect(str(self.db),timeout=15)
        db.row_factory=sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    def user(self, db, token):
        with self.sessions_lock:
            uid=self.sessions.get(token)
        if not uid:
            return None
        row=db.execute("SELECT id,name FROM users WHERE id=?",(uid,)).fetchone()
        return dict(row) if row else None

    def require_user(self, db, token):
        user=self.user(db,token)
        if not user:
            raise ValueError("请先登录本地账号。")
        return user

    def auth(self, db, action, data, old_token):
        name=social_string(data.get("name"),"用户名",24)
        password=data.get("password")
        if not isinstance(password,str) or not 1<=len(password)<=200:
            raise ValueError("请输入密码。")
        if action=="register":
            salt=secrets.token_hex(16)
            digest=hashlib.pbkdf2_hmac("sha256",password.encode(),bytes.fromhex(salt),180000).hex()
            uid=social_id()
            try:
                db.execute("INSERT INTO users VALUES(?,?,?,?,?)",(uid,name,name.casefold(),salt,digest))
            except sqlite3.IntegrityError:
                raise ValueError("该用户名已经注册，请登录或换一个名字。") from None
        else:
            row=db.execute("SELECT * FROM users WHERE normalized=?",(name.casefold(),)).fetchone()
            if not row:
                raise ValueError("用户名或密码错误。")
            digest=hashlib.pbkdf2_hmac("sha256",password.encode(),bytes.fromhex(row["salt"]),180000).hex()
            if not hmac.compare_digest(digest,row["digest"]):
                raise ValueError("用户名或密码错误。")
            uid,name=row["id"],row["name"]
        token=secrets.token_urlsafe(32)
        with self.sessions_lock:
            self.sessions.pop(old_token,None)
            self.sessions[token]=uid
        return {"token":token,"user":{"id":uid,"name":name}}

    def clip(self, db, key):
        if isinstance(key,str) and key in BUILTIN_CLIPS:
            return dict(BUILTIN_CLIPS[key])
        if isinstance(key,str) and key.startswith("local:"):
            row=db.execute("SELECT * FROM media WHERE id=? AND kind='original'",(key[6:],)).fetchone()
            if row:
                return self.clip_info(row)
        raise ValueError("找不到这个回合，请从素材库重新打开。")

    def clip_info(self,row):
        return {"id":"local:"+row["id"],"name":row["name"],"cut":min(4,row["duration"]),
                "duration":row["duration"],"url":"/media/"+row["id"],"builtin":None,"poster":row["poster"]}

    def comment_rows(self,db,clip):
        rows=db.execute("SELECT c.*,u.name AS username FROM comments c LEFT JOIN users u ON u.id=c.author WHERE c.clip=? ORDER BY c.created,c.rowid",(clip,)).fetchall()
        replies=db.execute("SELECT r.*,u.name AS username FROM replies r JOIN users u ON u.id=r.author JOIN comments c ON c.id=r.parent WHERE c.clip=? ORDER BY r.created,r.rowid",(clip,)).fetchall()
        grouped={}
        for row in replies:
            record=json.loads(row["payload"])
            record.update(id=row["id"],userId=row["author"],name=row["username"],created=row["created"])
            grouped.setdefault(row["parent"],[]).append(record)
        result=[]
        for row in rows:
            record=json.loads(row["payload"])
            record.update(id=row["id"],userId=row["author"],cut=row["cut"],created=row["created"])
            if row["username"]:
                record["name"]=row["username"]
            record["replies"]=grouped.get(row["id"],[])
            result.append(record)
        return result

    def plan(self,value,optional=False):
        if optional and value is None:
            return None
        if not isinstance(value,dict) or len(json_text(value))>65000:
            raise ValueError("打法信息无效。")
        social_string(value.get("route"),"打法",480)
        if value.get("kind") not in ("pass","drive","shot","custom"):
            raise ValueError("打法类型无效。")
        return value

    def state(self,db,user):
        clips=list(BUILTIN_CLIPS.values())
        clips+= [self.clip_info(row) for row in db.execute("SELECT * FROM media WHERE kind='original' ORDER BY created DESC")]
        users=[];inbox=[]
        if user:
            users=[dict(r) for r in db.execute("SELECT id,name FROM users WHERE id!=? ORDER BY name",(user["id"],))]
            for row in db.execute("SELECT i.*,u.name AS sender_name FROM invites i JOIN users u ON u.id=i.sender WHERE recipient=? ORDER BY created DESC",(user["id"],)):
                item=dict(row)
                item["video"]=self.clip(db,item["clip"])
                inbox.append(item)
        return {"user":user,"users":users,"clips":clips,"inbox":inbox}

    def leaderboard(self,db,data,user):
        scope=data.get("scope","clip")
        if scope not in ("clip","all"):
            raise ValueError("请选择本回合或全部回合排行榜。")
        clip=self.clip(db,data.get("clip"))["id"] if scope=="clip" else None
        query=("SELECT r.*,c.author AS opponent,c.clip,u.name AS challenger_name,"
               "v.name AS opponent_name FROM replies r JOIN comments c ON c.id=r.parent "
               "JOIN users u ON u.id=r.author JOIN users v ON v.id=c.author ")
        params=()
        if clip:
            query+="WHERE c.clip=? "
            params=(clip,)
        query+="ORDER BY r.created,r.rowid"
        fans={};seen=set();total=0
        for row in db.execute(query,params):
            if row["author"]==row["opponent"]:
                continue
            key=(row["author"],row["parent"])
            if key in seen:
                continue
            try:
                payload=json.loads(row["payload"])
            except (ValueError,TypeError):
                continue
            duel=payload.get("duel") if isinstance(payload,dict) else None
            if not isinstance(duel,dict):
                continue
            mine=plan_score(duel.get("mine"));theirs=plan_score(duel.get("theirs"))
            if mine is None or theirs is None:
                continue
            seen.add(key);total+=1
            for uid,name,score,other in (
                (row["author"],row["challenger_name"],mine["total"],theirs["total"]),
                (row["opponent"],row["opponent_name"],theirs["total"],mine["total"]),
            ):
                entry=fans.setdefault(uid,{"userId":uid,"name":name,"duels":0,
                                            "wins":0,"draws":0,"losses":0,"sum":0})
                entry["duels"]+=1;entry["sum"]+=score
                entry["wins" if score>other else "draws" if score==other else "losses"]+=1
        rows=list(fans.values())
        for row in rows:
            row["index"]=math.floor(row["sum"]/row["duels"]*10+.5)/10
            row["winRate"]=math.floor(row["wins"]/row["duels"]*1000+.5)/10
            del row["sum"]
        rows.sort(key=lambda row:(-row["index"],-row["wins"],-row["duels"],row["userId"]))
        for rank,row in enumerate(rows,1):
            row["rank"]=rank
        me=next((row for row in rows if user and row["userId"]==user["id"]),None)
        return {"scope":scope,"clip":clip,"rows":rows,"totalFans":len(rows),
                "totalDuels":total,"me":me,"rules":LEADERBOARD_RULES}

    def dispatch(self,action,data,token):
        with self.connection() as db:
            if action in ("login","register"):
                return self.auth(db,action,data,token)
            if action=="logout":
                with self.sessions_lock:
                    self.sessions.pop(token,None)
                return {}
            if action=="state":
                return self.state(db,self.user(db,token))
            if action=="comments":
                clip=self.clip(db,data.get("clip"))
                return {"comments":self.comment_rows(db,clip["id"])}
            if action=="leaderboard":
                return self.leaderboard(db,data,self.user(db,token))
            user=self.require_user(db,token)
            if action=="legacy":
                clip=self.clip(db,data.get("clip"))
                rows=data.get("rows")
                if not isinstance(rows,list):
                    raise ValueError("旧评论格式无效。")
                for item in rows:
                    if not isinstance(item,dict) or not isinstance(item.get("id"),str) or not isinstance(item.get("text"),str):
                        continue
                    original_id=item["id"]
                    item={k:item[k] for k in ("name","text","route","plan") if k in item}
                    # The migration key is stable for retries and preserves the old display name.
                    legacy_key=hashlib.sha256((clip["id"]+"\0"+original_id).encode()).hexdigest()
                    item["name"]=str(item.get("name") or "旧版球迷")[:24]
                    db.execute("INSERT OR IGNORE INTO comments VALUES(?,?,?,?,?,?)",
                               ("legacy-"+legacy_key,clip["id"],None,clip["cut"],json_text(item),social_now()))
                return {"comments":self.comment_rows(db,clip["id"])}
            if action=="comment":
                clip=self.clip(db,data.get("clip"))
                id=request_id(data)
                text=social_string(data.get("text"),"评论",280)
                plan=self.plan(data.get("plan"),optional=True)
                payload={"name":user["name"],"text":text,"route":plan["route"] if plan else "普通评论","plan":plan}
                db.execute("INSERT OR IGNORE INTO comments VALUES(?,?,?,?,?,?)",(id,clip["id"],user["id"],clip["cut"],json_text(payload),social_now()))
                return {"comments":self.comment_rows(db,clip["id"]),"id":id}
            if action=="reply":
                parent=social_string(data.get("parent"),"原评论",100)
                row=db.execute("SELECT * FROM comments WHERE id=?",(parent,)).fetchone()
                if not row:
                    raise ValueError("原评论已不可用。")
                id=request_id(data)
                record={"text":social_string(data.get("text",""),"回复",280,blank=True)}
                duel=data.get("duel")
                if duel is not None:
                    if not isinstance(duel,dict):
                        raise ValueError("对辩记录无效。")
                    mine=self.plan(duel.get("mine"))
                    theirs=self.plan(duel.get("theirs"))
                    # Store display percentages computed from the declared grades.
                    mine=dict(mine,scoring_snapshot=plan_score(mine))
                    theirs=dict(theirs,scoring_snapshot=plan_score(theirs))
                    record["duel"]={"mine":mine,"theirs":theirs,"mineName":user["name"],
                                    "theirName":json.loads(row["payload"]).get("name","球迷"),"cut":row["cut"]}
                elif not record["text"]:
                    raise ValueError("请先填写回复。")
                db.execute("INSERT OR IGNORE INTO replies VALUES(?,?,?,?,?)",(id,parent,user["id"],json_text(record),social_now()))
                return {"comments":self.comment_rows(db,row["clip"]),"id":id}
            if action=="invite":
                clip=self.clip(db,data.get("clip"))
                id=request_id(data)
                recipients=data.get("recipients")
                if not isinstance(recipients,list) or not recipients or any(not isinstance(x,str) for x in recipients):
                    raise ValueError("请至少选择一位球迷。")
                recipients=list(dict.fromkeys(recipients))
                message=social_string(data.get("message",""),"邀请附言",280,blank=True)
                note=data.get("note") or None
                if note and not db.execute("SELECT 1 FROM comments WHERE id=? AND clip=? AND author=?",(note,clip["id"],user["id"])).fetchone():
                    raise ValueError("请选择自己在本回合发表的评论。")
                for recipient in recipients:
                    if recipient==user["id"] or not db.execute("SELECT 1 FROM users WHERE id=?",(recipient,)).fetchone():
                        raise ValueError("邀请对象无效。")
                    db.execute("INSERT OR IGNORE INTO invites VALUES(?,?,?,?,?,?,?,?,NULL)",(id+"-"+recipient,user["id"],recipient,clip["id"],clip["cut"],note,message,social_now()))
                return {"sent":len(recipients)}
            if action=="read-invite":
                id=social_string(data.get("id"),"邀请",160)
                db.execute("UPDATE invites SET read_at=COALESCE(read_at,?) WHERE id=? AND recipient=?",(social_now(),id,user["id"]))
                return self.state(db,user)
            raise ValueError("未知的本地社交操作。")

    def upload(self,handler,token):
        with self.connection() as db:
            self.require_user(db,token)
        kind=handler.headers.get("X-Video-Kind")
        if kind not in ("original","branch"):
            raise ValueError("视频类型无效。")
        name=social_string(unquote(handler.headers.get("X-Video-Name","")),"视频名称",255)
        length=int(handler.headers.get("Content-Length","0"))
        duration=float(handler.headers.get("X-Video-Duration","0"))
        if length<=0 or not math.isfinite(duration) or duration<=0:
            raise ValueError("请导入可播放的视频。")
        mime=handler.headers.get_content_type()
        if not mime.startswith("video/"):
            mime=mimetypes.guess_type(name)[0] or "application/octet-stream"
        if not mime.startswith("video/"):
            mime="application/octet-stream"
        poster=handler.headers.get("X-Video-Poster","")
        if not (poster.startswith("data:image/jpeg;base64,") and len(poster)<=32000):
            poster=None
        digest=hashlib.sha256()
        tmp=None
        try:
            with tempfile.NamedTemporaryFile(dir=self.media_folder,delete=False) as out:
                tmp=Path(out.name)
                remaining=length
                while remaining:
                    chunk=handler.rfile.read(min(1024*1024,remaining))
                    if not chunk:
                        raise ValueError("视频传输中断，请重试。")
                    out.write(chunk)
                    digest.update(chunk)
                    remaining-=len(chunk)
            id=("o-" if kind=="original" else "b-")+digest.hexdigest()
            path=self.media_folder/id
            if not path.exists():
                try:
                    os.replace(tmp,path)
                    tmp=None
                except OSError:
                    if not path.exists():
                        raise
            with self.connection() as db:
                db.execute("INSERT OR IGNORE INTO media(id,kind,name,mime,duration,length,created,poster) VALUES(?,?,?,?,?,?,?,?)",(id,kind,name,mime,duration,length,social_now(),poster))
                row=db.execute("SELECT * FROM media WHERE id=?",(id,)).fetchone()
                return {"id":id,"name":row["name"],"url":"/media/"+id,"cut":min(4,row["duration"]),"duration":row["duration"],"poster":row["poster"]}
        finally:
            if tmp:
                tmp.unlink(missing_ok=True)

    def send_media(self,handler,id):
        if not re.fullmatch(r"[ob]-[a-f0-9]{64}",id):
            return handler.answer(404,{})
        with self.connection() as db:
            row=db.execute("SELECT * FROM media WHERE id=?",(id,)).fetchone()
        path=self.media_folder/id
        if not row or not path.is_file():
            return handler.answer(404,{})
        length=path.stat().st_size
        start,end=0,length-1
        range_header=handler.headers.get("Range")
        if range_header:
            match=re.fullmatch(r"bytes=(\d*)-(\d*)",range_header)
            if match and (match[1] or match[2]):
                if match[1]:
                    start=int(match[1]);end=min(end,int(match[2])) if match[2] else end
                else:
                    start=max(0,length-int(match[2]))
            else:
                start=length
            if start>=length or end<start:
                handler.send_response(416)
                handler.send_header("Content-Range","bytes */"+str(length))
                handler.end_headers()
                return
        handler.send_response(206 if range_header else 200)
        handler.send_header("Content-Type",row["mime"])
        handler.send_header("X-Content-Type-Options","nosniff")
        handler.send_header("Accept-Ranges","bytes")
        handler.send_header("Content-Length",str(end-start+1))
        if range_header:
            handler.send_header("Content-Range",f"bytes {start}-{end}/{length}")
        handler.end_headers()
        try:
            with path.open("rb") as video:
                video.seek(start)
                remaining=end-start+1
                while remaining:
                    chunk=video.read(min(1024*1024,remaining))
                    if not chunk:
                        break
                    handler.wfile.write(chunk)
                    remaining-=len(chunk)
        except (BrokenPipeError,ConnectionResetError):
            pass


class App(BaseHTTPRequestHandler):
    def send_data(self, code, content, kind):
        self.send_response(code)
        self.send_header("Content-Type",kind)
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Content-Length",str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def answer(self, code, obj):
        self.send_data(code,json.dumps(obj,ensure_ascii=False).encode(),"application/json; charset=utf-8")

    def expected_host(self):
        return "127.0.0.1:%d" % self.server.server_port

    def do_GET(self):
        if self.headers.get("Host") != self.expected_host():
            return self.answer(403,{"error":"仅允许本机访问。"})
        if self.path == "/":
            return self.send_data(200,self.server.page.read_bytes(),"text/html; charset=utf-8")
        if self.path.startswith("/media/"):
            return self.server.social.send_media(self,self.path[len("/media/"):])
        if self.path == "/api/settings":
            with lock:
                info = {"base":config["base"],"model":config["model"],"configured":bool(config["key"]),"vision":uses_frame(config["model"])}
            return self.answer(200,info)
        self.answer(404,{})

    def do_POST(self):
        if self.headers.get("Host") != self.expected_host() or self.headers.get("Origin") != "http://"+self.expected_host():
            return self.answer(403,{"error":"请从启动器打开的网页提交。"})
        token=self.headers.get("X-WhatIf-Token","")
        try:
            if self.path=="/api/social/upload":
                return self.answer(200,self.server.social.upload(self,token))
            if self.headers.get_content_type() != "application/json":
                return self.answer(403,{"error":"请求格式无效。"})
            length = int(self.headers.get("Content-Length",0))
            limit = 2_500_000 if self.path == "/api/predict" or self.path.startswith("/api/social/") else 48000
            if not 0 < length <= limit:
                raise ValueError("请求大小不正确。")
            data = json.loads(self.rfile.read(length))
            if not isinstance(data,dict):
                raise ValueError("请求格式无效。")
            if self.path.startswith("/api/social/"):
                return self.answer(200,self.server.social.dispatch(self.path[len("/api/social/"):],data,token))
            if self.path == "/api/predict":
                return self.answer(200,predict(data))
            if self.path == "/api/settings":
                base = checked_base(field(data,"base",2048))
                model = field(data,"model",250)
                key = data.get("key","")
                if not isinstance(key,str) or len(key)>4096 or any(ord(c)<33 or ord(c)>126 for c in key):
                    raise ValueError("请重新粘贴完整的 API Key。")
                with lock:
                    if not key and (base!=config["base"] or not config["key"]):
                        raise ValueError("使用新的接口地址时，请填入对应的 API Key。")
                    config.update(base=base,model=model,key=key or config["key"])
                return self.answer(200,{"configured":True,"vision":uses_frame(model)})
            self.answer(404,{})
        except (ValueError,UnicodeError) as error:
            self.answer(400,{"error":str(error)})
        except (sqlite3.Error,OSError) as error:
            print("Local data error:",error,flush=True)
            self.answer(500,{"error":"本地数据操作失败，请检查磁盘和启动器窗口后重试。"})

if __name__ == "__main__":
    folder = Path(__file__).resolve().parent
    page = next((p for p in sorted(folder.glob("*.html")) if b'id="llmSettings"' in p.read_bytes()),None)
    if not page:
        raise SystemExit("请把启动器和新版回合推演网页放在同一文件夹。")
    try:
        server = ThreadingHTTPServer(("127.0.0.1",18765),App)
    except OSError:
        server = ThreadingHTTPServer(("127.0.0.1",0),App)
    server.page = page
    server.social = SocialStore(folder/"whatif_local_data")
    url = "http://127.0.0.1:%d/" % server.server_port
    print("NBA What If  "+url+"\n请保持此窗口打开。在网页的「模型设置」中填写密钥。",flush=True)
    if not os.environ.get("WHATIF_NO_BROWSER"):
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
