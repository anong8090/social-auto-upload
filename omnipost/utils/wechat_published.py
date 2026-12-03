"""已发公众号内容的可机械核验项；不判断文章是否有价值。"""
import hashlib
import json
import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse


def normal(text):
    return re.sub(r"\s+", "", text or "")


def identity(record):
    value = record.get("id", record.get("appmsgid"))
    if isinstance(value, bool) or not str(value).isdigit():
        raise ValueError("缺少明确内容ID，重新读取后台列表")
    return int(value)


def kind(record):
    value = record.get("format", record.get("item_show_type"))
    if type(value) is not int or value not in (0, 8):
        raise ValueError("未知内容类型，重新读取平台文章/贴图类型，不根据标题猜测")
    return "article" if value == 0 else "picture"


def public_url(record):
    url = record.get("url", record.get("content_url", ""))
    parsed = urlparse(url)
    if (parsed.hostname != "mp.weixin.qq.com" or not parsed.path.startswith("/s")
            or re.search(r"[?&](token|tempkey|access_token)=", url)):
        raise ValueError("不是稳定的公众号原文链接，重新读取未删除内容")
    return url


def require_target(record, expected_id, expected_url, expected_kind="article"):
    if identity(record) != int(expected_id) or public_url(record) != expected_url:
        raise ValueError("ID或原文链接改变，停止操作并重新审查")
    if record.get("deleted", record.get("is_deleted", False)):
        raise ValueError("目标已删除，不继续修改或重建")
    if kind(record) != expected_kind:
        raise ValueError("内容类型与任务不符，禁止套用另一类内容的处理入口")


def require_same_kind(target, keep):
    if identity(target) == identity(keep):
        raise ValueError("删除目标和保留目标不能是同一内容")
    if kind(target) != kind(keep):
        raise ValueError("跨类型不算重复：文章只和文章、贴图只和贴图比较")
    for record in (target, keep):
        public_url(record)
        if record.get("deleted", record.get("is_deleted", False)):
            raise ValueError("比较对象已删除，重新审查同类内容")


def replacement_core(old, new):
    if not old or not new or old == new:
        raise ValueError("修订须提供非空且不同的完整旧句和新句")
    prefix = 0
    while prefix < min(len(old), len(new)) and old[prefix] == new[prefix]:
        prefix += 1
    suffix = 0
    while (suffix < min(len(old), len(new)) - prefix
           and old[-1 - suffix] == new[-1 - suffix]):
        suffix += 1
    # 纯加字也选中相邻原字符，编辑器不能对零长度选区弹出修改菜单。
    if prefix + suffix == len(old):
        if prefix:
            prefix -= 1
        else:
            suffix -= 1
    return {"old": old, "new": new, "prefix": prefix,
            "oldCore": old[prefix:len(old) - suffix if suffix else None],
            "newCore": new[prefix:len(new) - suffix if suffix else None]}


def pending_changes(body, changes):
    """只重放尚未生效且旧句唯一的修订；歧义直接拒绝。"""
    body = body.replace("\xa0", " ")
    pending = []
    for change in changes:
        c = replacement_core(change["old"], change["new"])
        without_new = body.replace(c["new"], "")
        if c["new"] in body and c["old"] not in without_new:
            continue
        if body.count(c["old"]) != 1 or c["new"] in body:
            raise ValueError("旧句缺失、不唯一或新旧句并存，先读取实际正文修正计划：" + c["old"])
        pending.append(c)
    return pending


def expected_body(body, changes):
    result = body.replace("\xa0", " ")
    for c in pending_changes(result, changes):
        result = result.replace(c["old"], c["new"], 1)
    return result


def verification_state(record, body, expected):
    # 公开原文优先于旧扫码弹窗；扫码通过和审核中都不算公开完成。
    if normal(body) == normal(expected):
        return "public_complete"
    if not record.get("can_modify"):
        return "review_pending"
    return "public_not_updated"


def validate_quota(text):
    match = re.search(r"已修改正文文字(\d+)/(\d+)", text)
    if not match or int(match[1]) > int(match[2]):
        raise ValueError("未取得有效平台修改额度，禁止提交；按当前页面限额缩小本批")
    return {"used": int(match[1]), "limit": int(match[2])}


def validate_backup(record, folder):
    folder = Path(folder).resolve()
    if not (folder / "backup.json").is_file():
        raise ValueError("缺少完整备份清单，先用wechat_published.py backup重新备份")
    data = json.loads((folder / "backup.json").read_text())
    if data.get("id") != identity(record) or data.get("kind") != kind(record):
        raise ValueError("备份ID或类型不符，使用backup子命令重新备份")
    if data.get("url") != public_url(record):
        raise ValueError("备份原文链接不符")
    files = data.get("media", [])
    if kind(record) == "picture":
        expected = record.get("media_urls")
        if not expected or [x.get("source_url") for x in files] != expected:
            raise ValueError("贴图轮播未完整备份：核对后台全部图片及顺序，不能只存首图")
    for item in [data["body"], data["html"], *files]:
        path = (folder / item["file"]).resolve()
        if not path.is_relative_to(folder) or not path.is_file():
            raise ValueError("备份文件缺失或路径越界")
        if hashlib.sha256(path.read_bytes()).hexdigest() != item["sha256"]:
            raise ValueError("备份文件发生变化，重新备份后再操作")
    if kind(record) == "article":
        parser = _Images()
        parser.feed((folder / data["html"]["file"]).read_text())
        if list(dict.fromkeys(parser.urls)) != [x.get("source_url") for x in files]:
            raise ValueError("正文图片未完整备份，重新读取HTML中的全部图片")
    return data


class _Images(HTMLParser):
    def __init__(self):
        super().__init__()
        self.urls = []

    def handle_starttag(self, tag, attrs):
        if tag == "img":
            attrs = dict(attrs)
            url = attrs.get("data-src") or attrs.get("src", "")
            if url.startswith("http"):
                self.urls.append(url)
