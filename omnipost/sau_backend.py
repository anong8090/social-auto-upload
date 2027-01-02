import asyncio
import json
import os
import requests
import sqlite3
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from queue import Queue
from flask_cors import CORS
from myUtils.auth import check_cookie
from myUtils import content_lines, ip_report, ledger, preflight, publish_record
from myUtils.preflight import (
    BANNED_PLATFORMS,
    PLATFORM_NAMES as PREFLIGHT_PLATFORM_NAMES,
    PlatformBlockedError,
    assert_platform_allowed,
    check_account_file,
)
from flask import Flask, request, jsonify, Response, render_template, send_from_directory
from myUtils.login import get_tencent_cookie, douyin_cookie_gen, get_ks_cookie, xiaohongshu_cookie_gen, baijiahao_cookie_gen, bilibili_cookie_gen, toutiao_cookie_gen, sohu_cookie_gen, zhihu_cookie_gen, tieba_cookie_gen, weibo_cookie_gen, wechat_mp_cookie_gen, wangyi_cookie_gen, dayu_cookie_gen, qiehao_cookie_gen
from myUtils.postVideo import post_video_tencent, post_article_tencent, post_video_DouYin, post_video_ks, post_video_xhs, post_note_xhs, post_video_baijiahao, post_video_bilibili, post_video_toutiao, post_article_toutiao, post_article_baijiahao, post_article_sohu, post_article_zhihu, post_article_tieba, post_article_weibo, post_article_wechat_mp, post_article_wangyi, post_article_dayu, post_article_qiehao
from uploader.douyin_uploader.content_stats import (
    DouyinStatsSyncError,
    ensure_content_stats_table,
    replace_account_stats,
    row_to_stat_item,
    sync_recent_items_sync as sync_douyin_content_stats,
)
from uploader.ks_uploader.content_stats import (
    KuaishouStatsSyncError,
    sync_recent_items_sync as sync_kuaishou_content_stats,
)
from uploader.xiaohongshu_uploader.content_stats import (
    XiaohongshuStatsSyncError,
    sync_recent_items_sync as sync_xiaohongshu_content_stats,
)
from uploader.bilibili_uploader.content_stats import (
    BilibiliStatsSyncError,
    sync_recent_items_sync as sync_bilibili_content_stats,
)

SUPPORTED_STATS_PLATFORMS = {
    "douyin": {"type": 3, "label": "抖音"},
    "kuaishou": {"type": 4, "label": "快手"},
    "xiaohongshu": {"type": 1, "label": "小红书"},
    "bilibili": {"type": 6, "label": "B站"},
}

import conf as app_conf
from conf import BASE_DIR
from myUtils.dingtalk import (
    DingTalkPushError,
    format_multi_account_stats_markdown,
    send_markdown,
)


def _dingtalk_webhook_url() -> str:
    return (getattr(app_conf, "DINGTALK_WEBHOOK_URL", None) or "").strip()


def _dingtalk_secret() -> str:
    return (getattr(app_conf, "DINGTALK_SECRET", None) or "").strip()


def _dingtalk_rehost_covers() -> bool:
    return bool(getattr(app_conf, "DINGTALK_REHOST_COVERS", True))


def _dingtalk_push_covers() -> bool:
    return bool(getattr(app_conf, "DINGTALK_PUSH_COVERS", True))


active_queues = {}
app = Flask(__name__)


def _db_path():
    return Path(BASE_DIR / "db" / "database.db")


PLATFORM_NAME_MAP = preflight.PLATFORM_NAMES

def add_publish_history(platform_type, account_name, content_type, title, content, tags, files, status='publishing', tieba_fid=None, tieba_kw=None, episode=None, topic=None, product_id=None):
    """写入发布记录，统一委托 myUtils.publish_record（状态枚举与新增字段）。"""
    return publish_record.create_record(
        _db_path(),
        platform_type=int(platform_type),
        platform_name=PLATFORM_NAME_MAP.get(int(platform_type), f'平台{platform_type}'),
        account_name=str(account_name),
        content_type=content_type,
        title=title,
        content=content or '',
        tags=tags or [],
        files=files or [],
        status=status,
        episode=episode,
        topic=topic,
        tieba_fid=tieba_fid,
        tieba_kw=tieba_kw,
        product_id=product_id,
    )

def update_publish_history(history_id, status, error_msg=None, published_url=None, platform_item_id=None):
    """更新发布记录终态；published_at 只在 published 时写入。"""
    publish_record.finish_record(
        _db_path(),
        history_id,
        status,
        published_url=published_url,
        platform_item_id=platform_item_id,
        error_msg=error_msg,
    )


def _collect_published_link(platform_type, title):
    """发布成功后从平台后台采集公开链接；失败返回 ("", "")，不打断主流程。"""
    try:
        from myUtils.link_collector import collect_sync

        account = preflight.get_account(_db_path(), int(platform_type))
        if not account:
            return "", ""
        cookie = preflight.resolve_cookie_path(BASE_DIR, str(account.get("filePath") or ""))
        return collect_sync(int(platform_type), cookie, title or "")
    except Exception as exc:  # noqa: BLE001
        print(f"⚠️ 发布链接采集跳过: {exc}", flush=True)
        return "", ""

@app.route('/getPublishHistory', methods=['GET'])
def get_publish_history():
    try:
        page = int(request.args.get('page', 1))
        page_size = int(request.args.get('pageSize', 20))
        platform = request.args.get('platform')
        status = request.args.get('status')
        content_line = request.args.get('contentLine', '').strip()
        keyword = request.args.get('keyword', '').strip()

        offset = (page - 1) * page_size
        conditions = []
        params = []

        if platform:
            conditions.append("platform_type = ?")
            params.append(int(platform))
        if status:
            # 兼容旧前端传的 success/1 等历史取值
            conditions.append("status = ?")
            params.append(publish_record.normalize_status(status))
        if content_line:
            line_cond, line_params = ledger.line_group_sql(content_line, "content_line")
            if line_cond:
                conditions.append(line_cond)
                params.extend(line_params)
        if keyword:
            conditions.append("(title LIKE ? OR content LIKE ?)")
            params.extend([f"%{keyword}%", f"%{keyword}%"])

        where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""

        with sqlite3.connect(_db_path()) as conn:
            publish_record.ensure_publish_history_schema(_db_path())
            conn.row_factory = sqlite3.Row
            cur = conn.cursor()
            
            cur.execute(f"SELECT COUNT(*) as total FROM publish_history {where_clause}", params)
            total = cur.fetchone()['total']

            query_sql = f"""
                SELECT id, platform_type, platform_name, account_name, content_type,
                       title, content, tags, files, status, error_msg, created_at, published_at,
                       published_url, platform_item_id, episode, topic, screenshot_dir, content_line
                FROM publish_history
                {where_clause}
                ORDER BY COALESCE(published_at, created_at) DESC, id DESC
                LIMIT ? OFFSET ?
            """
            cur.execute(query_sql, params + [page_size, offset])
            rows = [dict(row) for row in cur.fetchall()]

            for item in rows:
                try:
                    item['files'] = json.loads(item['files']) if item['files'] else []
                except Exception:
                    item['files'] = [item['files']] if item['files'] else []
                item['tags'] = [t for t in (item['tags'] or '').split(',') if t]
                f_code, f_label = ledger.resolve_content_form(
                    item.get('platform_type'),
                    item.get('content_type'),
                    None,
                    item.get('title'),
                )
                item['form_code'] = f_code
                item['form_label'] = f_label

            return jsonify({"code": 200, "data": {"list": rows, "total": total}, "msg": None}), 200
    except Exception as e:
        return jsonify({"code": 500, "msg": f"获取发布历史失败: {e}", "data": None}), 500

@app.route('/deletePublishHistory', methods=['POST'])
def delete_publish_history():
    try:
        data = request.get_json() or {}
        history_id = data.get('id')
        if not history_id:
            return jsonify({"code": 400, "msg": "缺少历史记录 ID", "data": None}), 400
        with sqlite3.connect(_db_path()) as conn:
            cur = conn.cursor()
            cur.execute("DELETE FROM publish_history WHERE id = ?", (history_id,))
            conn.commit()
        return jsonify({"code": 200, "msg": "删除成功", "data": None}), 200
    except Exception as e:
        return jsonify({"code": 500, "msg": f"删除失败: {e}", "data": None}), 500

@app.route('/retryPublish', methods=['POST'])
def retry_publish():
    try:
        data = request.get_json() or {}
        history_id = data.get('id')
        if not history_id:
            return jsonify({"code": 400, "msg": "缺少历史记录 ID", "data": None}), 400

        with sqlite3.connect(_db_path()) as conn:
            conn.row_factory = sqlite3.Row
            cur = conn.cursor()
            cur.execute("SELECT * FROM publish_history WHERE id = ?", (history_id,))
            record = cur.fetchone()
            if not record:
                return jsonify({"code": 404, "msg": "未找到对应的发布记录", "data": None}), 404
            record = dict(record)

            platform_type = record.get('platform_type')
            account_name = record.get('account_name')

            if not platform_type or int(platform_type) == 16 or int(platform_type) not in range(1, 16):
                return jsonify({"code": 400, "msg": f"平台 {PLATFORM_NAME_MAP.get(int(platform_type or 0), platform_type)} 不支持后端自动重试", "data": None}), 400

            # 封禁平台禁止重试
            try:
                assert_platform_allowed(int(platform_type))
            except PlatformBlockedError as exc:
                return jsonify({"code": 403, "msg": str(exc), "data": None}), 403

            cur.execute("SELECT filePath FROM user_info WHERE userName = ? AND type = ?", (account_name, platform_type))
            acc = cur.fetchone()
            if not acc:
                cur.execute("SELECT filePath FROM user_info WHERE type = ?", (platform_type,))
                acc = cur.fetchone()
            if not acc:
                return jsonify({"code": 400, "msg": "未找到该平台绑定的有效账号，请先在账号管理中添加", "data": None}), 400
            account_file = acc['filePath']

            cur.execute('''
                UPDATE publish_history 
                SET status = 'publishing', error_msg = NULL, published_at = NULL 
                WHERE id = ?
            ''', (history_id,))
            conn.commit()

        content_type = record.get('content_type') or 'video'
        title = record.get('title') or ''
        article_body = record.get('content') or ''
        tags = [t for t in (record.get('tags') or '').split(',') if t]

        file_list = []
        if record.get('files'):
            try:
                parsed_files = json.loads(record['files'])
                if isinstance(parsed_files, list):
                    file_list = [f if isinstance(f, str) else (f.get('path') or f.get('filename') or '') for f in parsed_files]
            except Exception:
                file_list = [f for f in record['files'].split(',') if f]

        thumbnail_path = file_list[0] if file_list else ''
        account_list = [account_file]

        def do_retry():
            try:
                print(f"🔄 正在重试发布任务 #{history_id}: type={platform_type}, title={title}", flush=True)
                match platform_type:
                    case 1:
                        if content_type == 'article':
                            post_note_xhs(title, file_list, article_body, tags, account_list, False, 1, ['10:00'], 0, False, False)
                        else:
                            post_video_xhs(title, file_list, tags, account_list, 0, 0, 1, ['10:00'], 0, False, False)
                    case 2:
                        post_video_tencent(title, file_list, tags, account_list, 0, 0, 1, ['10:00'], 0, False, False, False)
                    case 3:
                        post_video_DouYin(title, file_list, tags, account_list, 0, 0, 1, ['10:00'], 0, '', '', '', False, False)
                    case 4:
                        post_video_ks(title, file_list, tags, account_list, 0, 0, 1, ['10:00'], 0, False, False)
                    case 5:
                        if content_type == 'article':
                            post_article_baijiahao(title, article_body, tags, account_list, 0, 1, ['10:00'], 0, False, thumbnail_path)
                        else:
                            post_video_baijiahao(title, file_list, tags, account_list, 0, 0, 1, ['10:00'], 0, False)
                    case 6:
                        post_video_bilibili(title, file_list, tags, account_list, 0, 0, 1, ['10:00'], 0, False, None)
                    case 7:
                        if content_type == 'article':
                            post_article_toutiao(title, article_body, tags, account_list, 0, 1, ['10:00'], 0, False, thumbnail_path, [])
                        else:
                            post_video_toutiao(title, file_list, tags, account_list, 0, 0, 1, ['10:00'], 0, False)
                    case 8:
                        post_article_sohu(title, article_body, tags, account_list, 0, 1, ['10:00'], 0, False, thumbnail_path, None, file_list)
                    case 9:
                        post_article_zhihu(title, article_body, tags, account_list, 0, 1, ['10:00'], 0, False, thumbnail_path, None)
                    case 10:
                        tieba_fid_h = record.get('tieba_fid') or None
                        tieba_kw_h = record.get('tieba_kw') or None
                        post_article_tieba(title, article_body, tags, account_list, fid=tieba_fid_h, kw=tieba_kw_h, enableTimer=False,
                                           videos_per_day=1, daily_times=['10:00'], start_days=0, dry_run=False,
                                           cover_path=thumbnail_path, is_draft=True)
                    case 11:
                        post_article_weibo(title, article_body, tags, account_list, False, 1, ['10:00'], 0, False, thumbnail_path, False, file_list)
                    case 12:
                        post_article_wechat_mp(title, article_body, tags, account_list, False, 1, ['10:00'], 0, False, thumbnail_path, True, file_list=file_list)
                    case 13:
                        post_article_wangyi(title, article_body, tags, account_list, False, 1, ['10:00'], 0, False, thumbnail_path, False, file_list)
                    case 14:
                        post_article_dayu(title, article_body, tags, account_list, False, 1, ['10:00'], 0, False, thumbnail_path, False, file_list)
                    case 15:
                        post_article_qiehao(title, article_body, tags, account_list, False, 1, ['10:00'], 0, False, thumbnail_path, False, file_list)
                print(f"✅ 重试发布任务完成: #{history_id}", flush=True)
                _url, _item_id = _collect_published_link(platform_type, title)
                update_publish_history(
                    history_id,
                    publish_record.STATUS_PUBLISHED,
                    published_url=_url,
                    platform_item_id=_item_id,
                )
            except Exception as e:
                print(f"❌ 重试发布任务出错: {e}", flush=True)
                update_publish_history(history_id, 'failed', error_msg=str(e))

        t = threading.Thread(target=do_retry, daemon=True)
        t.start()

        return jsonify({"code": 200, "msg": "已重新提交发布任务", "data": {"id": history_id}}), 200
    except Exception as e:
        print(f"重试发布失败: {e}")
        return jsonify({"code": 500, "msg": f"重试失败: {e}", "data": None}), 500

def _ensure_publish_drafts_columns(conn=None):
    publish_record.ensure_publish_drafts_schema(_db_path())

@app.route('/saveDraft', methods=['POST'])
def save_draft():
    try:
        data = request.get_json() or {}
        draft_id = data.get('id')
        title = data.get('title', '')
        platform_type = data.get('platform_type') or data.get('type') or 1
        platform_name = PLATFORM_NAME_MAP.get(int(platform_type), f'平台{platform_type}')
        content_type = data.get('content_type') or data.get('contentType') or 'note'
        body = data.get('body') or data.get('articleBody') or ''
        tags = data.get('tags', [])
        tags_str = ','.join(tags) if isinstance(tags, list) else str(tags or '')
        files = data.get('files') or data.get('fileList') or []
        files_json = json.dumps(files, ensure_ascii=False) if isinstance(files, (list, tuple)) else str(files or '')
        account_ids = data.get('account_ids') or data.get('selectedAccounts') or []
        account_ids_json = json.dumps(account_ids, ensure_ascii=False) if isinstance(account_ids, list) else str(account_ids or '')
        ai_generated = 1 if data.get('aiGenerated') else 0
        dry_run = 1 if data.get('dryRun') else 0
        status = data.get('status', 'draft')
        completion_note = data.get('completion_note')
        synced_platforms = data.get('synced_platforms')
        content_line = (data.get('content_line') or 'general').strip() or 'general'

        with sqlite3.connect(_db_path()) as conn:
            _ensure_publish_drafts_columns(conn)
            cur = conn.cursor()
            if draft_id:
                cur.execute('''
                    UPDATE publish_drafts
                    SET title = ?, platform_type = ?, platform_name = ?, content_type = ?,
                        body = ?, tags = ?, files_json = ?, account_ids_json = ?,
                        ai_generated = ?, dry_run = ?, 
                        status = COALESCE(?, status),
                        completion_note = CASE WHEN ? IS NOT NULL THEN ? ELSE completion_note END,
                        synced_platforms = CASE WHEN ? IS NOT NULL THEN ? ELSE synced_platforms END,
                        content_line = COALESCE(?, content_line),
                        updated_at = datetime('now', 'localtime')
                    WHERE id = ?
                ''', (title, platform_type, platform_name, content_type, body, tags_str, files_json, account_ids_json, ai_generated, dry_run, status, completion_note, completion_note, synced_platforms, synced_platforms, content_line, draft_id))
            else:
                cur.execute('''
                    INSERT INTO publish_drafts
                    (title, platform_type, platform_name, content_type, body, tags, files_json, account_ids_json, ai_generated, dry_run, status, completion_note, synced_platforms, content_line, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now', 'localtime'), datetime('now', 'localtime'))
                ''', (title, platform_type, platform_name, content_type, body, tags_str, files_json, account_ids_json, ai_generated, dry_run, status, completion_note, synced_platforms, content_line))
                draft_id = cur.lastrowid
            conn.commit()

        return jsonify({"code": 200, "msg": "草稿保存成功", "data": {"id": draft_id}}), 200
    except Exception as e:
        return jsonify({"code": 500, "msg": f"保存草稿失败: {e}", "data": None}), 500

@app.route('/updateDraftStatus', methods=['POST'])
def update_draft_status():
    try:
        data = request.get_json() or {}
        draft_id = data.get('id')
        if not draft_id:
            return jsonify({"code": 400, "msg": "缺少草稿 ID", "data": None}), 400
        status = data.get('status', 'draft')
        completion_note = data.get('completion_note')
        synced_platforms = data.get('synced_platforms')

        with sqlite3.connect(_db_path()) as conn:
            _ensure_publish_drafts_columns(conn)
            cur = conn.cursor()
            cur.execute('''
                UPDATE publish_drafts
                SET status = ?,
                    completion_note = CASE WHEN ? IS NOT NULL THEN ? ELSE completion_note END,
                    synced_platforms = CASE WHEN ? IS NOT NULL THEN ? ELSE synced_platforms END,
                    updated_at = datetime('now', 'localtime')
                WHERE id = ?
            ''', (status, completion_note, completion_note, synced_platforms, synced_platforms, draft_id))
            conn.commit()
        return jsonify({"code": 200, "msg": "草稿状态更新成功", "data": {"id": draft_id, "status": status}}), 200
    except Exception as e:
        return jsonify({"code": 500, "msg": f"更新草稿状态失败: {e}", "data": None}), 500

@app.route('/getLedgerOverview', methods=['GET'])
def get_ledger_overview_api():
    """发布台账总览：按通用宣发 / 个人 IP 分组聚合各平台已发、审核中、草稿数与下次排期。"""
    try:
        data = ledger.get_ledger_overview(_db_path())
        return jsonify({"code": 200, "data": data, "msg": None}), 200
    except Exception as e:
        return jsonify({"code": 500, "msg": f"获取发布台账总览失败: {e}", "data": None}), 500


@app.route('/getTopicBoard', methods=['GET'])
def get_topic_board_api():
    """个人 IP 选题库只读看板：关联 TOPICS.md 真源与 SQLite 草稿/发布进度。"""
    try:
        data = ledger.get_topic_board(_db_path())
        return jsonify({"code": 200, "data": data, "msg": None}), 200
    except Exception as e:
        return jsonify({"code": 500, "msg": f"获取选题库看板失败: {e}", "data": None}), 500


@app.route('/getPersonalIpReport', methods=['GET'])
def get_personal_ip_report_api():
    """个人 IP 三平台（小红书 / 微信公众号 / X）运营报告只读聚合接口。"""
    try:
        import sys as _sys
        scripts_dir = str(Path(__file__).resolve().parent / "scripts")
        if scripts_dir not in _sys.path:
            _sys.path.insert(0, scripts_dir)
        import sync_ip_report

        cfg = content_lines.operating_report_config("personal")
        label = str(cfg.get("launchd_label") or "com.omnipost.ip_report")
        data = ip_report.build_ip_operating_report(
            _db_path(), launchd_loaded=sync_ip_report.is_launchd_loaded(label)
        )
        return jsonify({"code": 200, "data": data, "msg": None}), 200
    except Exception as e:
        return jsonify({"code": 500, "msg": f"获取个人 IP 运营报告失败: {e}", "data": None}), 500


@app.route('/syncPersonalIpReport', methods=['POST'])
def sync_personal_ip_report_api():
    """通过 ego-browser 只读同步三端创作者后台最新数据并刷新运营报告（显式暴露异常）。"""
    try:
        import sys as _sys
        scripts_dir = str(Path(__file__).resolve().parent / "scripts")
        if scripts_dir not in _sys.path:
            _sys.path.insert(0, scripts_dir)
        import sync_ip_report

        body = request.get_json(silent=True) or {}
        raw_platforms = body.get("platforms")
        platforms = None
        if isinstance(raw_platforms, list) and raw_platforms:
            platforms = [int(x) for x in raw_platforms]

        res = sync_ip_report.run_sync(
            db_path=_db_path(),
            trigger_source="manual",
            platforms=platforms,
        )
        if res["status"] == "failed":
            err_msg = "；".join(res.get("errors") or ["全部平台采集失败"])
            return jsonify({"code": 502, "msg": f"采集失败：{err_msg}", "data": res.get("report")}), 502
        if res["status"] == "partial_error":
            warn_msg = "部分平台采集存在告警：" + "；".join(res.get("errors") or [])
            return jsonify({"code": 200, "msg": warn_msg, "data": res.get("report")}), 200
        return jsonify(
            {
                "code": 200,
                "msg": f"同步完成：更新 {res.get('items_upserted', 0)} 条数据",
                "data": res.get("report"),
            }
        ), 200
    except sync_ip_report.IpReportSyncBusyError as e:
        return jsonify({"code": 409, "msg": str(e), "data": None}), 409
    except Exception as e:
        return jsonify({"code": 500, "msg": f"同步个人 IP 运营报告失败: {e}", "data": None}), 500


@app.route('/updateDraftPlan', methods=['POST'])
def update_draft_plan():
    """更新草稿的计划发布时间、备注与排期状态（draft | scheduled）。"""
    try:
        data = request.get_json() or {}
        draft_id = data.get('id')
        draft_key = data.get('draft_key')
        if draft_id is None and not draft_key:
            return jsonify({"code": 400, "msg": "缺少草稿 id 或 draft_key", "data": None}), 400
        planned_arg = ... if 'planned_at' not in data else data.get('planned_at')
        ref_arg = ... if 'external_ref' not in data else data.get('external_ref')
        status_arg = data.get('status')
        updated = ledger.set_draft_plan(
            _db_path(),
            draft_id=int(draft_id) if draft_id is not None else None,
            draft_key=str(draft_key) if draft_key else None,
            planned_at=planned_arg,
            external_ref=ref_arg,
            status=status_arg if status_arg else None,
        )
        return jsonify({"code": 200, "msg": "排期已更新", "data": updated}), 200
    except ValueError as e:
        return jsonify({"code": 400, "msg": str(e), "data": None}), 400
    except LookupError as e:
        return jsonify({"code": 404, "msg": str(e), "data": None}), 404
    except Exception as e:
        return jsonify({"code": 500, "msg": f"更新排期失败: {e}", "data": None}), 500


@app.route('/getDrafts', methods=['GET'])
def get_drafts():
    try:
        filter_status = (request.args.get('status') or '').strip()
        filter_line = (request.args.get('contentLine') or '').strip()
        filter_platform = (request.args.get('platform') or '').strip()
        filter_topic_key = (request.args.get('topicKey') or '').strip()
        publish_record.ensure_publish_drafts_schema(_db_path())
        with sqlite3.connect(_db_path()) as conn:
            conn.row_factory = sqlite3.Row
            cur = conn.cursor()
            conditions, params = [], []
            if filter_status == 'all':
                pass
            elif filter_status:
                conditions.append("status = ?")
                params.append(filter_status)
            else:
                conditions.append("COALESCE(status, 'draft') IN ('draft', 'scheduled')")
            if filter_line:
                line_cond, line_params = ledger.line_group_sql(filter_line, "content_line")
                if line_cond:
                    conditions.append(line_cond)
                    params.extend(line_params)
            if filter_platform:
                conditions.append("platform_type = ?")
                params.append(int(filter_platform))
            if filter_topic_key:
                conditions.append("draft_key LIKE ?")
                params.append(f"personal:{filter_topic_key}:%")
            where_sql = f"WHERE {' AND '.join(conditions)}" if conditions else ""
            cur.execute(
                f"""SELECT * FROM publish_drafts {where_sql}
                    ORDER BY
                      CASE WHEN planned_at IS NULL OR TRIM(planned_at) = '' THEN 0 ELSE 1 END ASC,
                      planned_at ASC,
                      updated_at DESC,
                      id DESC""",
                params,
            )
            rows = [dict(r) for r in cur.fetchall()]
            for item in rows:
                try:
                    item['files'] = json.loads(item['files_json']) if item.get('files_json') else []
                except Exception:
                    item['files'] = []
                try:
                    item['account_ids'] = json.loads(item['account_ids_json']) if item.get('account_ids_json') else []
                except Exception:
                    item['account_ids'] = []
                item['tags'] = [t for t in (item.get('tags') or '').split(',') if t]
                if not item.get('status'):
                    item['status'] = 'draft'
                f_code, f_label = ledger.resolve_content_form(
                    item.get('platform_type'),
                    item.get('content_type'),
                    item.get('draft_key'),
                    item.get('title'),
                )
                item['form_code'] = f_code
                item['form_label'] = f_label
        return jsonify({"code": 200, "data": rows, "msg": None}), 200
    except Exception as e:
        return jsonify({"code": 500, "msg": f"获取草稿列表失败: {e}", "data": None}), 500

@app.route('/deleteDraft', methods=['POST'])
def delete_draft():
    try:
        data = request.get_json() or {}
        draft_ids = data.get('ids')
        draft_id = data.get('id')
        if draft_ids and isinstance(draft_ids, list):
            target_ids = [int(x) for x in draft_ids if x is not None]
        elif draft_id is not None:
            target_ids = [int(draft_id)]
        else:
            return jsonify({"code": 400, "msg": "缺少草稿 ID", "data": None}), 400

        if not target_ids:
            return jsonify({"code": 400, "msg": "未提供有效的草稿 ID", "data": None}), 400

        placeholders = ','.join(['?'] * len(target_ids))
        with sqlite3.connect(_db_path()) as conn:
            cur = conn.cursor()
            cur.execute(f"DELETE FROM publish_drafts WHERE id IN ({placeholders})", target_ids)
            conn.commit()
        return jsonify({"code": 200, "msg": f"已删除 {len(target_ids)} 篇草稿", "data": {"deleted_count": len(target_ids)}}), 200
    except Exception as e:
        return jsonify({"code": 500, "msg": f"删除草稿失败: {e}", "data": None}), 500


@app.route('/confirmDrafts', methods=['POST'])
def confirm_drafts():
    """将选中的个人 IP 草稿标记为已发布/审核中（保留草稿行归档，不硬删）。

    - 严禁静默把非法/缺失 platform_type 改成 1；
    - 通用宣发草稿拒绝在前端裸写库绕过飞书台账，提示统一走 `publish_episode.py --record-published`。
    """
    try:
        data = request.get_json() or {}
        draft_ids = data.get('ids')
        draft_id = data.get('id')
        if draft_ids and isinstance(draft_ids, list):
            target_ids = [int(x) for x in draft_ids if x is not None]
        elif draft_id is not None:
            target_ids = [int(draft_id)]
        else:
            return jsonify({"code": 400, "msg": "缺少草稿 ID", "data": None}), 400

        if not target_ids:
            return jsonify({"code": 400, "msg": "未选择任何草稿", "data": None}), 400

        published_url = (data.get('published_url') or '').strip()
        target_status = (data.get('status') or 'published').strip().lower()
        published_at = (data.get('published_at') or '').strip() or None
        if target_status not in (publish_record.STATUS_PUBLISHED, publish_record.STATUS_UNDER_REVIEW):
            return jsonify({"code": 400, "msg": "状态仅允许 published 或 under_review", "data": None}), 400

        publish_record.ensure_publish_drafts_schema(_db_path())
        publish_record.ensure_publish_history_schema(_db_path())

        with sqlite3.connect(_db_path()) as conn:
            conn.row_factory = sqlite3.Row
            placeholders = ','.join(['?'] * len(target_ids))
            draft_rows = [
                dict(r)
                for r in conn.execute(
                    f"SELECT * FROM publish_drafts WHERE id IN ({placeholders}) ORDER BY id ASC",
                    target_ids,
                ).fetchall()
            ]
        if not draft_rows:
            return jsonify({"code": 404, "msg": "未找到对应的草稿记录", "data": None}), 404

        for d in draft_rows:
            raw_pt = d.get('platform_type')
            if raw_pt is None or int(raw_pt) <= 0 or int(raw_pt) not in PLATFORM_NAME_MAP:
                return jsonify({"code": 400, "msg": f"草稿 #{d.get('id')} 平台码非法：{raw_pt!r}", "data": None}), 400
            line_grp = content_lines.line_group(d.get('content_line') or 'general')
            if line_grp != 'personal':
                return jsonify({
                    "code": 400,
                    "msg": f"通用宣发草稿 #{d.get('id')} 请使用 publish_episode.py --record-published 完结，避免绕过飞书台账",
                    "data": None,
                }), 400

        results = []
        for d in draft_rows:
            res = ledger.record_personal_published(
                _db_path(),
                platform_type=int(d['platform_type']),
                title=d.get('title') or '',
                published_url=published_url if len(draft_rows) == 1 else '',
                published_at=published_at,
                status=target_status,
                draft_key=d.get('draft_key'),
                external_ref=d.get('external_ref'),
                content=d.get('body') or '',
                content_type=d.get('content_type') or 'article',
                files=d.get('files_json') or '[]',
                tags=d.get('tags') or '',
            )
            results.append(res)

        return jsonify({
            "code": 200,
            "msg": f"已确认完结 {len(results)} 篇个人 IP 草稿并更新发布台账",
            "data": {"confirmed_count": len(results), "history_ids": [r["id"] for r in results]},
        }), 200
    except ValueError as e:
        return jsonify({"code": 400, "msg": str(e), "data": None}), 400
    except Exception as e:
        return jsonify({"code": 500, "msg": f"确认完结草稿失败: {e}", "data": None}), 500


def _row_to_stat_item(row):
    return row_to_stat_item(row)


def _load_stats_payload(conn, platform: str, account_id: int):
    ensure_content_stats_table(conn)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    cur.execute(
        """
        SELECT * FROM content_stats
        WHERE platform = ? AND account_id = ?
        ORDER BY published_at DESC, id DESC
        """,
        (platform, account_id),
    )
    rows = cur.fetchall()
    last = rows[0]["synced_at"] if rows else None
    return {"items": [_row_to_stat_item(r) for r in rows], "lastSyncedAt": last}

#允许所有来源跨域访问
CORS(app)

# 限制上传文件大小为160MB
app.config['MAX_CONTENT_LENGTH'] = 160 * 1024 * 1024

# 获取前端打包目录（优先 sau_frontend/dist，回退 current_dir 兼容旧部署）
current_dir = os.path.dirname(os.path.abspath(__file__))
_dist_dir = os.path.join(current_dir, 'sau_frontend', 'dist')
FRONTEND_DIR = _dist_dir if os.path.isdir(_dist_dir) else current_dir

# 处理所有静态资源请求
@app.route('/assets/<path:filename>')
def custom_static(filename):
    return send_from_directory(os.path.join(FRONTEND_DIR, 'assets'), filename)

@app.route('/favicon.ico')
def favicon():
    icon_dir = FRONTEND_DIR if os.path.exists(os.path.join(FRONTEND_DIR, 'vite.svg')) else os.path.join(FRONTEND_DIR, 'assets')
    return send_from_directory(icon_dir, 'vite.svg')

@app.route('/vite.svg')
def vite_svg():
    icon_dir = FRONTEND_DIR if os.path.exists(os.path.join(FRONTEND_DIR, 'vite.svg')) else os.path.join(FRONTEND_DIR, 'assets')
    return send_from_directory(icon_dir, 'vite.svg')

@app.route('/')
def index():
    return send_from_directory(FRONTEND_DIR, 'index.html')

@app.route('/upload', methods=['POST'])
def upload_file():
    if 'file' not in request.files:
        return jsonify({
            "code": 400,
            "data": None,
            "msg": "No file part in the request"
        }), 400
    file = request.files['file']
    if file.filename == '':
        return jsonify({
            "code": 400,
            "data": None,
            "msg": "No selected file"
        }), 400
    try:
        # 保存文件到指定位置
        uuid_v1 = uuid.uuid1()
        print(f"UUID v1: {uuid_v1}")
        save_dir = Path(BASE_DIR / "videoFile")
        os.makedirs(save_dir, exist_ok=True)
        filepath = Path(save_dir / f"{uuid_v1}_{file.filename}")
        file.save(filepath)
        return jsonify({"code":200,"msg": "File uploaded successfully", "data": f"{uuid_v1}_{file.filename}"}), 200
    except Exception as e:
        return jsonify({"code":500,"msg": str(e),"data":None}), 500

@app.route('/downloadRemoteImage', methods=['POST'])
def download_remote_image():
    try:
        data = request.get_json() or {}
        img_url = data.get('url', '').strip()
        if not img_url:
            return jsonify({"code": 400, "msg": "未提供图片URL", "data": None}), 400

        save_dir = Path(BASE_DIR / "videoFile")
        os.makedirs(save_dir, exist_ok=True)

        # 支持 base64 data url
        if img_url.startswith('data:image/'):
            import base64
            header, encoded = img_url.split(',', 1)
            ext = 'png'
            if 'jpeg' in header or 'jpg' in header:
                ext = 'jpg'
            elif 'webp' in header:
                ext = 'webp'
            elif 'gif' in header:
                ext = 'gif'
            data_bytes = base64.b64decode(encoded)
            filename = f"{uuid.uuid1()}_remote.{ext}"
            filepath = Path(BASE_DIR / "videoFile" / filename)
            with open(filepath, 'wb') as f:
                f.write(data_bytes)
            return jsonify({
                "code": 200,
                "msg": "图片转存成功",
                "data": {
                    "filename": filename,
                    "name": filename,
                    "url": f"http://localhost:5409/getFile?filename={filename}",
                    "path": str(filepath),
                    "size": len(data_bytes)
                }
            }), 200

        # 普通 http/https 图片下载
        headers = {
            'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36',
            'Referer': img_url
        }
        res = requests.get(img_url, headers=headers, timeout=15)
        if res.status_code != 200 or not res.content:
            return jsonify({"code": 400, "msg": f"远程图片下载失败: HTTP {res.status_code}", "data": None}), 400

        # 判断后缀
        ext = 'jpg'
        content_type = res.headers.get('Content-Type', '')
        if 'png' in content_type:
            ext = 'png'
        elif 'webp' in content_type:
            ext = 'webp'
        elif 'gif' in content_type:
            ext = 'gif'
        elif '.' in img_url.split('?')[0]:
            possible_ext = img_url.split('?')[0].split('.')[-1].lower()
            if possible_ext in ['jpg', 'jpeg', 'png', 'webp', 'gif']:
                ext = possible_ext

        filename = f"{uuid.uuid1()}_remote.{ext}"
        filepath = Path(BASE_DIR / "videoFile" / filename)
        with open(filepath, 'wb') as f:
            f.write(res.content)

        return jsonify({
            "code": 200,
            "msg": "远程图片抓取成功",
            "data": {
                "filename": filename,
                "name": filename,
                "url": f"http://localhost:5409/getFile?filename={filename}",
                "path": str(filepath),
                "size": len(res.content)
            }
        }), 200
    except Exception as e:
        print(f"下载远程图片出错: {e}")
        return jsonify({"code": 500, "msg": f"下载失败: {e}", "data": None}), 500

@app.route('/getFile', methods=['GET'])
def get_file():
    # 获取 filename 参数
    filename = request.args.get('filename')

    if not filename:
        return jsonify({"code": 400, "msg": "filename is required", "data": None}), 400

    # 防止路径穿越攻击
    if '..' in filename or filename.startswith('/'):
        return jsonify({"code": 400, "msg": "Invalid filename", "data": None}), 400

    # 拼接完整路径
    file_path = str(Path(BASE_DIR / "videoFile"))

    # 返回文件
    return send_from_directory(file_path,filename)


@app.route('/uploadSave', methods=['POST'])
def upload_save():
    if 'file' not in request.files:
        return jsonify({
            "code": 400,
            "data": None,
            "msg": "No file part in the request"
        }), 400

    file = request.files['file']
    if file.filename == '':
        return jsonify({
            "code": 400,
            "data": None,
            "msg": "No selected file"
        }), 400

    # 获取表单中的自定义文件名（可选）
    custom_filename = request.form.get('filename', None)
    if custom_filename:
        filename = custom_filename + "." + file.filename.split('.')[-1]
    else:
        filename = file.filename

    try:
        # 生成 UUID v1
        uuid_v1 = uuid.uuid1()
        print(f"UUID v1: {uuid_v1}")

        # 构造文件名和路径
        final_filename = f"{uuid_v1}_{filename}"
        filepath = Path(BASE_DIR / "videoFile" / f"{uuid_v1}_{filename}")

        # 保存文件
        file.save(filepath)

        with sqlite3.connect(Path(BASE_DIR / "db" / "database.db")) as conn:
            cursor = conn.cursor()
            cursor.execute('''
                                INSERT INTO file_records (filename, filesize, file_path)
            VALUES (?, ?, ?)
                                ''', (filename, round(float(os.path.getsize(filepath)) / (1024 * 1024),2), final_filename))
            conn.commit()
            print("✅ 上传文件已记录")

        return jsonify({
            "code": 200,
            "msg": "File uploaded and saved successfully",
            "data": {
                "filename": filename,
                "filepath": final_filename
            }
        }), 200

    except Exception as e:
        print(f"Upload failed: {e}")
        return jsonify({
            "code": 500,
            "msg": f"upload failed: {e}",
            "data": None
        }), 500

@app.route('/getFiles', methods=['GET'])
def get_all_files():
    try:
        # 使用 with 自动管理数据库连接
        with sqlite3.connect(Path(BASE_DIR / "db" / "database.db")) as conn:
            conn.row_factory = sqlite3.Row  # 允许通过列名访问结果
            cursor = conn.cursor()

            # 查询所有记录
            cursor.execute("SELECT * FROM file_records")
            rows = cursor.fetchall()
            
            # 将结果转为字典列表，并提取UUID
            data = []
            for row in rows:
                row_dict = dict(row)
                # 从 file_path 中提取 UUID (文件名的第一部分，下划线前)
                if row_dict.get('file_path'):
                    file_path_parts = row_dict['file_path'].split('_', 1)  # 只分割第一个下划线
                    if len(file_path_parts) > 0:
                        row_dict['uuid'] = file_path_parts[0]  # UUID 部分
                    else:
                        row_dict['uuid'] = ''
                else:
                    row_dict['uuid'] = ''
                data.append(row_dict)

            return jsonify({
                "code": 200,
                "msg": "success",
                "data": data
            }), 200
    except Exception as e:
        return jsonify({
            "code": 500,
            "msg": str("get file failed!"),
            "data": None
        }), 500


@app.route("/getAccounts", methods=['GET'])
def getAccounts():
    """快速获取所有账号信息，不进行cookie验证"""
    try:
        with sqlite3.connect(Path(BASE_DIR / "db" / "database.db")) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            cursor.execute('''
            SELECT * FROM user_info''')
            rows = cursor.fetchall()
            rows_list = [list(row) for row in rows]

            return jsonify(
                {
                    "code": 200,
                    "msg": None,
                    "data": rows_list
                }), 200
    except Exception as e:
        return jsonify({
            "code": 500,
            "msg": f"获取账号列表失败: {str(e)}",
            "data": None
        }), 500


@app.route("/getValidAccounts",methods=['GET'])
async def getValidAccounts():
    platform_type = request.args.get('type')
    if platform_type is not None:
        try:
            platform_type = int(platform_type)
        except ValueError:
            return jsonify({
                "code": 400,
                "msg": "Invalid platform type",
                "data": None
            }), 400

    with sqlite3.connect(Path(BASE_DIR / "db" / "database.db")) as conn:
        cursor = conn.cursor()
        if platform_type is not None:
            cursor.execute('SELECT * FROM user_info WHERE type = ?', (platform_type,))
        else:
            cursor.execute('SELECT * FROM user_info')
        rows = cursor.fetchall()
        rows_list = [list(row) for row in rows]
        for row in rows_list:
            flag = await check_cookie(row[1],row[2])
            new_status = 1 if flag else 0
            row[4] = new_status
            cursor.execute('''
            UPDATE user_info 
            SET status = ? 
            WHERE id = ?
            ''', (new_status, row[0]))
            conn.commit()
        return jsonify(
                        {
                            "code": 200,
                            "msg": None,
                            "data": rows_list
                        }),200

@app.route('/deleteFile', methods=['GET'])
def delete_file():
    file_id = request.args.get('id')

    if not file_id or not file_id.isdigit():
        return jsonify({
            "code": 400,
            "msg": "Invalid or missing file ID",
            "data": None
        }), 400

    try:
        # 获取数据库连接
        with sqlite3.connect(Path(BASE_DIR / "db" / "database.db")) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()

            # 查询要删除的记录
            cursor.execute("SELECT * FROM file_records WHERE id = ?", (file_id,))
            record = cursor.fetchone()

            if not record:
                return jsonify({
                    "code": 404,
                    "msg": "File not found",
                    "data": None
                }), 404

            record = dict(record)

            # 获取文件路径并删除实际文件
            file_path = Path(BASE_DIR / "videoFile" / record['file_path'])
            if file_path.exists():
                try:
                    file_path.unlink()  # 删除文件
                    print(f"✅ 实际文件已删除: {file_path}")
                except Exception as e:
                    print(f"⚠️ 删除实际文件失败: {e}")
                    # 即使删除文件失败，也要继续删除数据库记录，避免数据不一致
            else:
                print(f"⚠️ 实际文件不存在: {file_path}")

            # 删除数据库记录
            cursor.execute("DELETE FROM file_records WHERE id = ?", (file_id,))
            conn.commit()

        return jsonify({
            "code": 200,
            "msg": "File deleted successfully",
            "data": {
                "id": record['id'],
                "filename": record['filename']
            }
        }), 200

    except Exception as e:
        return jsonify({
            "code": 500,
            "msg": str("delete failed!"),
            "data": None
        }), 500

@app.route('/deleteAccount', methods=['GET'])
def delete_account():
    account_id = request.args.get('id')

    if not account_id or not account_id.isdigit():
        return jsonify({
            "code": 400,
            "msg": "Invalid or missing account ID",
            "data": None
        }), 400

    account_id = int(account_id)

    try:
        # 获取数据库连接
        with sqlite3.connect(Path(BASE_DIR / "db" / "database.db")) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()

            # 查询要删除的记录
            cursor.execute("SELECT * FROM user_info WHERE id = ?", (account_id,))
            record = cursor.fetchone()

            if not record:
                return jsonify({
                    "code": 404,
                    "msg": "account not found",
                    "data": None
                }), 404

            record = dict(record)

            # 删除关联的cookie文件
            if record.get('filePath'):
                cookie_file_path = Path(BASE_DIR / "cookiesFile" / record['filePath'])
                if cookie_file_path.exists():
                    try:
                        cookie_file_path.unlink()
                        print(f"✅ Cookie文件已删除: {cookie_file_path}")
                    except Exception as e:
                        print(f"⚠️ 删除Cookie文件失败: {e}")

            # 删除数据库记录
            cursor.execute("DELETE FROM user_info WHERE id = ?", (account_id,))
            conn.commit()

        return jsonify({
            "code": 200,
            "msg": "account deleted successfully",
            "data": None
        }), 200

    except Exception as e:
        return jsonify({
            "code": 500,
            "msg": f"delete failed: {str(e)}",
            "data": None
        }), 500


# SSE 登录接口
@app.route('/login')
def login():
    # 1 小红书 2 视频号 3 抖音 4 快手 5 百家号 6 B站 7 今日头条 8 搜狐 9 知乎 10 百度贴吧
    type = request.args.get('type')
    # 账号名
    id = request.args.get('id')
    print(f"登录请求: type={type}, id={id}")

    # 模拟一个用于异步通信的队列
    status_queue = Queue()
    active_queues[id] = status_queue

    def on_close():
        print(f"清理队列: {id}")
        del active_queues[id]
    # 启动异步任务线程
    thread = threading.Thread(target=run_async_function, args=(type,id,status_queue), daemon=True)
    thread.start()
    response = Response(sse_stream(status_queue,), mimetype='text/event-stream')
    response.headers['Cache-Control'] = 'no-cache'
    response.headers['X-Accel-Buffering'] = 'no'  # 关键：禁用 Nginx 缓冲
    response.headers['Content-Type'] = 'text/event-stream'
    response.headers['Connection'] = 'keep-alive'
    return response

@app.route('/postVideo', methods=['POST'])
def postVideo():
    # 获取JSON数据
    data = request.get_json()

    if not data:
        return jsonify({"code": 400, "msg": "请求数据不能为空", "data": None}), 400

    # 从JSON数据中提取fileList和accountList
    file_list = data.get('fileList', [])
    account_list = data.get('accountList', [])
    type = data.get('type')
    title = data.get('title')
    tags = data.get('tags')
    category = data.get('category')
    enableTimer = data.get('enableTimer')
    if category == 0:
        category = None
    productLink = data.get('productLink', '')
    productTitle = data.get('productTitle', '')
    thumbnail_path = data.get('thumbnail', '') or data.get('coverImage', '')
    cover_images = data.get('coverImages') or data.get('cover_images') or []
    if isinstance(cover_images, str):
        cover_images = [x.strip() for x in cover_images.split(',') if x.strip()]
    elif not isinstance(cover_images, list):
        cover_images = []
    else:
        cover_images = [str(x).strip() for x in cover_images if str(x).strip()]
    # 兼容：仅传单图时并入 coverImages
    if thumbnail_path and str(thumbnail_path).strip() and str(thumbnail_path).strip() not in cover_images:
        if not cover_images:
            cover_images = [str(thumbnail_path).strip()]
    is_draft = data.get('isDraft', True)  # 默认统一保存为草稿
    ai_generated = data.get('aiGenerated', False)  # 抖音/快手/小红书/视频号 AI 内容声明
    dry_run = data.get('dryRun', False)  # 仅预览不发布：填完表后不点发布
    # B站创作声明 id：-1/1/2/3/4；None 表示不传
    bilibili_creation_statement = data.get('bilibiliCreationStatement', None)
    # 今日头条内容类型：video（默认）| article
    content_type = (data.get('contentType') or 'video').strip().lower()
    article_body = data.get('articleBody') or data.get('body') or ''
    # 今日头条图文作品声明（单选）
    work_statement = data.get('workStatement') or data.get('work_statement') or ''
    work_statements = data.get('workStatements') or data.get('work_statements') or []
    if work_statement and str(work_statement).strip():
        work_statements = [str(work_statement).strip()]
    elif isinstance(work_statements, str):
        work_statements = [work_statements] if work_statements.strip() else []
    elif not isinstance(work_statements, list):
        work_statements = []
    else:
        work_statements = [str(x).strip() for x in work_statements if str(x).strip()]
    # 单选：最多保留第一项
    work_statements = work_statements[:1]

    # 百度贴吧目标贴吧：优先 fid，其次 kw（前后端字段名兼容）
    tieba_fid = data.get('tiebaFid') or data.get('fid')
    tieba_kw = data.get('tiebaKw') or data.get('kw')

    videos_per_day = data.get('videosPerDay')
    daily_times = data.get('dailyTimes')
    start_days = data.get('startDays')

    if type is None or type == "":
        return jsonify({"code": 400, "msg": "平台类型不能为空", "data": None}), 400
    try:
        type = int(type)
    except (TypeError, ValueError):
        return jsonify({"code": 400, "msg": f"不支持的平台类型: {type}", "data": None}), 400

    # 封禁平台硬拦截：小红书（type=1）账号已封，任何入口都不得放行
    try:
        assert_platform_allowed(type)
    except PlatformBlockedError as exc:
        return jsonify({"code": 403, "msg": str(exc), "data": None}), 403

    # 发布预检：账号未绑定或 cookie 文件缺失时直接拒绝，避免跑到一半才发现
    _acc_ok, _acc_reason, _ = check_account_file(_db_path(), BASE_DIR, type)
    if not _acc_ok and not dry_run:
        return jsonify({"code": 400, "msg": f"发布前预检未通过: {_acc_reason}", "data": None}), 400

    episode = data.get('episode') or data.get('ep')
    topic = data.get('topic')

    # 支持图文文章的平台：1=小红书，2=视频号，5=百家号，7=今日头条，8=搜狐号，9=知乎，10=百度贴吧
    ARTICLE_CAPABLE_PLATFORMS = (1, 2, 5, 7, 8, 9, 10)
    # 搜狐号/知乎第一期仅支持图文
    if type == 8:
        content_type = 'article'
    if type == 9:
        content_type = 'article'
    is_article = (type in ARTICLE_CAPABLE_PLATFORMS and content_type == 'article')
    is_xhs_article = (type == 1 and content_type == 'article')
    is_tencent_article = (type == 2 and content_type == 'article')
    is_toutiao_article = (type == 7 and content_type == 'article')
    is_baijiahao_article = (type == 5 and content_type == 'article')
    is_sohu_article = (type == 8)
    is_zhihu_article = (type == 9)

    # 参数校验
    if is_xhs_article:
        if not file_list:
            return jsonify({"code": 400, "msg": "小红书图文模式必须上传至少1张图片", "data": None}), 400
        if len(file_list) > 9:
            return jsonify({"code": 400, "msg": "小红书图文最多支持9张图片", "data": None}), 400
    elif is_tencent_article:
        if not file_list:
            return jsonify({"code": 400, "msg": "视频号图文模式必须上传至少1张图片", "data": None}), 400
        if len(file_list) > 18:
            return jsonify({"code": 400, "msg": "视频号图文最多支持18张图片", "data": None}), 400
    elif not is_article and not file_list:
        return jsonify({"code": 400, "msg": "文件列表不能为空", "data": None}), 400
    if not account_list:
        return jsonify({"code": 400, "msg": "账号列表不能为空", "data": None}), 400
    if type == 10 and not tieba_fid and not tieba_kw:
        return jsonify({"code": 400, "msg": "百度贴吧发帖必须指定 fid（贴吧 ID）或 kw（贴吧名）", "data": None}), 400
    if is_article and not is_xhs_article and not is_tencent_article:
        if not title or not str(title).strip():
            return jsonify({"code": 400, "msg": "文章标题不能为空", "data": None}), 400
        if is_sohu_article:
            title_len = len(str(title).strip())
            if title_len < 5 or title_len > 72:
                return jsonify({"code": 400, "msg": "搜狐号文章标题需 5-72 个字", "data": None}), 400
        if is_zhihu_article:
            title_len = len(str(title).strip())
            if title_len > 100:
                return jsonify({"code": 400, "msg": "知乎文章标题最多 100 个字", "data": None}), 400
        if not article_body or not str(article_body).strip():
            return jsonify({"code": 400, "msg": "文章正文不能为空", "data": None}), 400
        # 百家号图文标题下限 2 字
        if is_baijiahao_article and len(str(title).strip()) < 2:
            return jsonify({"code": 400, "msg": "百家号图文标题至少 2 个字", "data": None}), 400
        if is_baijiahao_article and not str(thumbnail_path or "").strip():
            return jsonify({"code": 400, "msg": "百家号图文展示封面不能为空", "data": None}), 400
    # 小红书（1）、视频号（2）、抖音（3）、快手（4）标题非必填，其它平台仍必填
    elif type not in (1, 2, 3, 4) and not title:
        return jsonify({"code": 400, "msg": "标题不能为空", "data": None}), 400
    if title is None:
        title = ""
    if is_tencent_article and title:
        title = str(title).strip()[:22]
    if is_sohu_article:
        title = str(title).strip()[:72]
    if is_zhihu_article:
        title = str(title).strip()[:100]
    if bilibili_creation_statement is not None and bilibili_creation_statement != "":
        try:
            bilibili_creation_statement = int(bilibili_creation_statement)
        except (TypeError, ValueError):
            return jsonify({"code": 400, "msg": f"非法的创作声明: {bilibili_creation_statement}", "data": None}), 400
    else:
        bilibili_creation_statement = None

    # 打印获取到的数据（仅作为示例）
    print("File List:", file_list)
    print("Account List:", account_list)
    print(
        f"enableTimer={enableTimer}, dryRun={dry_run}, aiGenerated={ai_generated}, "
        f"bilibiliCreationStatement={bilibili_creation_statement}, "
        f"contentType={content_type}, cover={thumbnail_path}, workStatements={work_statements}, isDraft={is_draft}",
        flush=True,
    )

    # 参数校验通过后，在后台线程中执行发布任务，避免阻塞Flask主线程。
    # 前端拿到的 200 只表示“任务已提交”，不代表平台已经发布成功。
    def run_publish_task():
        try:
            print(
                f"🧵 后台发布线程启动: type={type}, title={title}, dryRun={dry_run}, isDraft={is_draft}, contentType={content_type}",
                flush=True,
            )
            match type:
                case 1:
                    if is_xhs_article:
                        post_note_xhs(title, file_list, article_body, tags, account_list, enableTimer, videos_per_day, daily_times,
                                      start_days, dry_run, ai_generated, is_draft)
                    else:
                        post_video_xhs(title, file_list, tags, account_list, category, enableTimer, videos_per_day, daily_times,
                                       start_days, dry_run, ai_generated, is_draft)
                case 2:
                    if is_tencent_article:
                        post_article_tencent(
                            title=title,
                            files=file_list,
                            note=article_body,
                            tags=tags,
                            account_file=account_list,
                            enableTimer=enableTimer,
                            videos_per_day=videos_per_day,
                            daily_times=daily_times,
                            start_days=start_days,
                            dry_run=dry_run,
                            ai_generated=ai_generated,
                            is_draft=is_draft,
                        )
                    else:
                        post_video_tencent(title, file_list, tags, account_list, category, enableTimer, videos_per_day, daily_times,
                                           start_days, is_draft, dry_run, ai_generated)
                case 3:
                    post_video_DouYin(title, file_list, tags, account_list, category, enableTimer, videos_per_day, daily_times,
                              start_days, thumbnail_path, productLink, productTitle, ai_generated, dry_run)
                case 4:
                    post_video_ks(title, file_list, tags, account_list, category, enableTimer, videos_per_day, daily_times,
                              start_days, dry_run, ai_generated)
                case 5:
                    if content_type == 'article':
                        post_article_baijiahao(
                            title,
                            article_body,
                            tags,
                            account_list,
                            enableTimer,
                            videos_per_day,
                            daily_times,
                            start_days,
                            dry_run,
                            thumbnail_path,
                        )
                    else:
                        post_video_baijiahao(title, file_list, tags, account_list, category, enableTimer, videos_per_day, daily_times,
                                  start_days, dry_run)
                case 6:
                    post_video_bilibili(title, file_list, tags, account_list, category, enableTimer, videos_per_day, daily_times,
                              start_days, dry_run, bilibili_creation_statement)
                case 7:
                    if content_type == 'article':
                        post_article_toutiao(
                            title,
                            article_body,
                            tags,
                            account_list,
                            enableTimer,
                            videos_per_day,
                            daily_times,
                            start_days,
                            dry_run,
                            thumbnail_path,
                            work_statements,
                        )
                    else:
                        post_video_toutiao(title, file_list, tags, account_list, category, enableTimer, videos_per_day, daily_times,
                                  start_days, dry_run)
                case 8:
                    post_article_sohu(
                        title,
                        article_body,
                        tags,
                        account_list,
                        enableTimer,
                        videos_per_day,
                        daily_times,
                        start_days,
                        dry_run,
                        thumbnail_path,
                        work_statements[0] if work_statements else (work_statement or None),
                        cover_images,
                    )
                case 9:
                    post_article_zhihu(
                        title,
                        article_body,
                        tags,
                        account_list,
                        enableTimer,
                        videos_per_day,
                        daily_times,
                        start_days,
                        dry_run,
                        thumbnail_path,
                        work_statements[0] if work_statements else (work_statement or None),
                        is_draft=is_draft,
                    )
                case 10:
                    post_article_tieba(
                        title,
                        article_body,
                        tags,
                        account_list,
                        fid=tieba_fid,
                        kw=tieba_kw,
                        enableTimer=enableTimer,
                        videos_per_day=videos_per_day,
                        daily_times=daily_times,
                        start_days=start_days,
                        dry_run=dry_run,
                        cover_path=thumbnail_path,
                        is_draft=is_draft,
                    )
                case 11:
                    post_article_weibo(
                        title,
                        article_body,
                        tags,
                        account_list,
                        enableTimer=enableTimer,
                        videos_per_day=videos_per_day,
                        daily_times=daily_times,
                        start_days=start_days,
                        dry_run=dry_run,
                        cover_path=thumbnail_path,
                        is_draft=is_draft,
                        file_list=file_list,
                    )
                case 12:
                    post_article_wechat_mp(
                        title,
                        article_body,
                        tags,
                        account_list,
                        enableTimer=enableTimer,
                        videos_per_day=videos_per_day,
                        daily_times=daily_times,
                        start_days=start_days,
                        dry_run=dry_run,
                        cover_path=thumbnail_path,
                        is_draft=is_draft,
                        file_list=file_list,
                    )
                case 13:
                    post_article_wangyi(
                        title,
                        article_body,
                        tags,
                        account_list,
                        enableTimer=enableTimer,
                        videos_per_day=videos_per_day,
                        daily_times=daily_times,
                        start_days=start_days,
                        dry_run=dry_run,
                        cover_path=thumbnail_path,
                        is_draft=is_draft,
                        file_list=file_list,
                    )
                case 14:
                    post_article_dayu(
                        title,
                        article_body,
                        tags,
                        account_list,
                        enableTimer=enableTimer,
                        videos_per_day=videos_per_day,
                        daily_times=daily_times,
                        start_days=start_days,
                        dry_run=dry_run,
                        cover_path=thumbnail_path,
                        is_draft=is_draft,
                        file_list=file_list,
                    )
                case 15:
                    post_article_qiehao(
                        title,
                        article_body,
                        tags,
                        account_list,
                        enableTimer=enableTimer,
                        videos_per_day=videos_per_day,
                        daily_times=daily_times,
                        start_days=start_days,
                        dry_run=dry_run,
                        cover_path=thumbnail_path,
                        is_draft=is_draft,
                        file_list=file_list,
                    )
            print(f"✅ 发布任务完成: type={type}, title={title}", flush=True)
            if dry_run:
                status_result = publish_record.STATUS_PREVIEW
            elif is_draft:
                status_result = publish_record.STATUS_DRAFT
            else:
                status_result = publish_record.STATUS_PUBLISHED

            published_url, platform_item_id = "", ""
            if status_result == publish_record.STATUS_PUBLISHED:
                published_url, platform_item_id = _collect_published_link(type, title)
            update_publish_history(
                history_id,
                status_result,
                published_url=published_url,
                platform_item_id=platform_item_id,
            )
        except Exception as e:
            print(f"❌ 发布任务出错: {str(e)}", flush=True)
            import traceback
            traceback.print_exc()
            update_publish_history(history_id, 'failed', error_msg=str(e))

    # 查出账号用户名并写入发布历史表
    account_names = []
    try:
        with sqlite3.connect(_db_path()) as conn:
            conn.row_factory = sqlite3.Row
            cur = conn.cursor()
            for acc in account_list:
                cur.execute("SELECT userName FROM user_info WHERE filePath = ? OR id = ?", (str(acc), str(acc)))
                r = cur.fetchone()
                account_names.append(r['userName'] if r else str(acc))
    except Exception:
        account_names = [str(x) for x in account_list]

    history_id = add_publish_history(
        platform_type=type,
        account_name=', '.join(account_names) if account_names else '未知账号',
        content_type=content_type,
        title=title,
        content=article_body if is_article else (tags if isinstance(tags, str) else ''),
        tags=tags,
        files=file_list if (file_list and len(file_list) > 0) else (cover_images if (cover_images and len(cover_images) > 0) else ([thumbnail_path] if thumbnail_path else [])),
        status='preview' if dry_run else 'publishing',
        tieba_fid=tieba_fid if type == 10 else None,
        tieba_kw=tieba_kw if type == 10 else None,
        episode=episode,
        topic=topic,
    )

    thread = threading.Thread(target=run_publish_task, daemon=True)
    thread.start()

    if type == 6 and dry_run:
        submit_msg = "B站仅预览模式不会实际上传（无浏览器可预览）"
    elif type == 6:
        submit_msg = "B站无官方草稿箱机制，已直接提交上传并在后台执行"
    elif type == 4 and dry_run:
        submit_msg = "快手仅预览模式已提交：仅预览不发布"
    elif type == 4:
        submit_msg = "快手无官方草稿箱机制，已直接提交发布并在后台执行"
    elif dry_run:
        submit_msg = "发布任务已提交：仅预览不发布模式"
    elif is_draft:
        submit_msg = "发布任务已提交：已保存至官方草稿箱，请前往对应平台或手机 APP 确认后发布"
    else:
        submit_msg = "发布任务已提交，正在后台执行"

    return jsonify(
        {
            "code": 200,
            "msg": submit_msg,
            "data": None
        }), 200


@app.route('/updateUserinfo', methods=['POST'])
def updateUserinfo():
    # 获取JSON数据
    data = request.get_json()

    # 从JSON数据中提取 type 和 userName
    user_id = data.get('id')
    type = data.get('type')
    userName = data.get('userName')
    try:
        # 获取数据库连接
        with sqlite3.connect(Path(BASE_DIR / "db" / "database.db")) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()

            # 更新数据库记录
            cursor.execute('''
                           UPDATE user_info
                           SET type     = ?,
                               userName = ?
                           WHERE id = ?;
                           ''', (type, userName, user_id))
            conn.commit()

        return jsonify({
            "code": 200,
            "msg": "account update successfully",
            "data": None
        }), 200

    except Exception as e:
        return jsonify({
            "code": 500,
            "msg": str("update failed!"),
            "data": None
        }), 500

@app.route('/postVideoBatch', methods=['POST'])
def postVideoBatch():
    data_list = request.get_json()

    if not isinstance(data_list, list):
        return jsonify({"code": 400, "msg": "Expected a JSON array", "data": None}), 400
    for data in data_list:
        # 从JSON数据中提取fileList和accountList
        file_list = data.get('fileList', [])
        account_list = data.get('accountList', [])
        type = data.get('type')
        title = data.get('title')
        tags = data.get('tags')
        category = data.get('category')
        enableTimer = data.get('enableTimer')
        if category == 0:
            category = None
        productLink = data.get('productLink', '')
        productTitle = data.get('productTitle', '')
        is_draft = data.get('isDraft', False)
        ai_generated = data.get('aiGenerated', False)
        dry_run = data.get('dryRun', False)
        thumbnail_path = data.get('thumbnail', '') or data.get('coverImage', '')
        cover_images = data.get('coverImages') or data.get('cover_images') or []
        if isinstance(cover_images, str):
            cover_images = [x.strip() for x in cover_images.split(',') if x.strip()]
        elif not isinstance(cover_images, list):
            cover_images = []
        else:
            cover_images = [str(x).strip() for x in cover_images if str(x).strip()]
        if thumbnail_path and str(thumbnail_path).strip() and str(thumbnail_path).strip() not in cover_images:
            if not cover_images:
                cover_images = [str(thumbnail_path).strip()]
        content_type = (data.get('contentType') or 'video').strip().lower()
        article_body = data.get('articleBody') or data.get('body') or ''
        work_statement = data.get('workStatement') or data.get('work_statement') or ''
        work_statements = data.get('workStatements') or data.get('work_statements') or []
        if work_statement and str(work_statement).strip():
            work_statements = [str(work_statement).strip()]
        elif isinstance(work_statements, str):
            work_statements = [work_statements] if work_statements.strip() else []
        elif not isinstance(work_statements, list):
            work_statements = []
        else:
            work_statements = [str(x).strip() for x in work_statements if str(x).strip()]
        work_statements = work_statements[:1]
        bilibili_creation_statement = data.get('bilibiliCreationStatement', None)
        if bilibili_creation_statement is not None and bilibili_creation_statement != "":
            try:
                bilibili_creation_statement = int(bilibili_creation_statement)
            except (TypeError, ValueError):
                bilibili_creation_statement = None
        else:
            bilibili_creation_statement = None

        videos_per_day = data.get('videosPerDay')
        daily_times = data.get('dailyTimes')
        start_days = data.get('startDays')
        # 搜狐号/知乎第一期仅支持图文
        if type == 8:
            content_type = 'article'
            title_text = str(title or "").strip()
            if len(title_text) < 5 or len(title_text) > 72:
                return jsonify({"code": 400, "msg": "搜狐号文章标题需 5-72 个字", "data": None}), 400
            title = title_text[:72]
        if type == 9:
            content_type = 'article'
            title_text = str(title or "").strip()
            if len(title_text) > 100:
                return jsonify({"code": 400, "msg": "知乎文章标题最多 100 个字", "data": None}), 400
            title = title_text[:100]
        is_baijiahao_article = (type == 5 and content_type == 'article')
        if is_baijiahao_article and not str(thumbnail_path or "").strip():
            return jsonify({"code": 400, "msg": "百家号图文展示封面不能为空", "data": None}), 400
        # 打印获取到的数据（仅作为示例）
        print("File List:", file_list)
        print("Account List:", account_list)
        match type:
            case 1:
                if content_type == 'article':
                    post_note_xhs(title, file_list, article_body, tags, account_list, enableTimer, videos_per_day, daily_times,
                                  start_days, dry_run, ai_generated)
                else:
                    post_video_xhs(title, file_list, tags, account_list, category, enableTimer, videos_per_day, daily_times,
                                   start_days, dry_run, ai_generated)
            case 2:
                post_video_tencent(title, file_list, tags, account_list, category, enableTimer, videos_per_day, daily_times,
                                   start_days, is_draft, dry_run, ai_generated)
            case 3:
                post_video_DouYin(title, file_list, tags, account_list, category, enableTimer, videos_per_day, daily_times,
                          start_days, thumbnail_path, productLink, productTitle, ai_generated, dry_run)
            case 4:
                post_video_ks(title, file_list, tags, account_list, category, enableTimer, videos_per_day, daily_times,
                          start_days, dry_run)
            case 5:
                if content_type == 'article':
                    post_article_baijiahao(
                        title,
                        article_body,
                        tags,
                        account_list,
                        enableTimer,
                        videos_per_day,
                        daily_times,
                        start_days,
                        dry_run,
                        thumbnail_path,
                    )
                else:
                    post_video_baijiahao(title, file_list, tags, account_list, category, enableTimer, videos_per_day, daily_times,
                              start_days, dry_run)
            case 6:
                post_video_bilibili(title, file_list, tags, account_list, category, enableTimer, videos_per_day, daily_times,
                          start_days, dry_run, bilibili_creation_statement)
            case 7:
                if content_type == 'article':
                    post_article_toutiao(
                        title,
                        article_body,
                        tags,
                        account_list,
                        enableTimer,
                        videos_per_day,
                        daily_times,
                        start_days,
                        dry_run,
                        thumbnail_path,
                        work_statements,
                    )
                else:
                    post_video_toutiao(title, file_list, tags, account_list, category, enableTimer, videos_per_day, daily_times,
                              start_days, dry_run)
            case 8:
                post_article_sohu(
                    title,
                    article_body,
                    tags,
                    account_list,
                    enableTimer,
                    videos_per_day,
                    daily_times,
                    start_days,
                    dry_run,
                    thumbnail_path,
                    work_statements[0] if work_statements else (work_statement or None),
                    cover_images,
                )
            case 9:
                post_article_zhihu(
                    title,
                    article_body,
                    tags,
                    account_list,
                    enableTimer,
                    videos_per_day,
                    daily_times,
                    start_days,
                    dry_run,
                    thumbnail_path,
                    work_statements[0] if work_statements else (work_statement or None),
                    is_draft=is_draft,
                )
            case 10:
                tieba_fid = data.get('tiebaFid') or data.get('fid')
                tieba_kw = data.get('tiebaKw') or data.get('kw')
                post_article_tieba(
                    title,
                    article_body,
                    tags,
                    account_list,
                    fid=tieba_fid,
                    kw=tieba_kw,
                    enableTimer=enableTimer,
                    videos_per_day=videos_per_day,
                    daily_times=daily_times,
                    start_days=start_days,
                    dry_run=dry_run,
                    cover_path=thumbnail_path,
                    is_draft=is_draft,
                )
            case 11:
                post_article_weibo(
                    title,
                    article_body,
                    tags,
                    account_list,
                    enableTimer=enableTimer,
                    videos_per_day=videos_per_day,
                    daily_times=daily_times,
                    start_days=start_days,
                    dry_run=dry_run,
                    cover_path=thumbnail_path,
                    is_draft=is_draft,
                    file_list=file_list,
                )
            case 12:
                post_article_wechat_mp(
                    title,
                    article_body,
                    tags,
                    account_list,
                    enableTimer=enableTimer,
                    videos_per_day=videos_per_day,
                    daily_times=daily_times,
                    start_days=start_days,
                    dry_run=dry_run,
                    cover_path=thumbnail_path,
                    is_draft=is_draft,
                    file_list=file_list,
                )
            case 13:
                post_article_wangyi(
                    title,
                    article_body,
                    tags,
                    account_list,
                    enableTimer=enableTimer,
                    videos_per_day=videos_per_day,
                    daily_times=daily_times,
                    start_days=start_days,
                    dry_run=dry_run,
                    cover_path=thumbnail_path,
                    is_draft=is_draft,
                    file_list=file_list,
                )
            case 14:
                post_article_dayu(
                    title,
                    article_body,
                    tags,
                    account_list,
                    enableTimer=enableTimer,
                    videos_per_day=videos_per_day,
                    daily_times=daily_times,
                    start_days=start_days,
                    dry_run=dry_run,
                    cover_path=thumbnail_path,
                    is_draft=is_draft,
                    file_list=file_list,
                )
            case 15:
                post_article_qiehao(
                    title,
                    article_body,
                    tags,
                    account_list,
                    enableTimer=enableTimer,
                    videos_per_day=videos_per_day,
                    daily_times=daily_times,
                    start_days=start_days,
                    dry_run=dry_run,
                    cover_path=thumbnail_path,
                    is_draft=is_draft,
                    file_list=file_list,
                )
    # 返回响应给客户端
    return jsonify(
        {
            "code": 200,
            "msg": None,
            "data": None
        }), 200

# Cookie文件上传API
@app.route('/uploadCookie', methods=['POST'])
def upload_cookie():
    try:
        if 'file' not in request.files:
            return jsonify({
                "code": 400,
                "msg": "没有找到Cookie文件",
                "data": None
            }), 400

        file = request.files['file']
        if file.filename == '':
            return jsonify({
                "code": 400,
                "msg": "Cookie文件名不能为空",
                "data": None
            }), 400

        if not file.filename.endswith('.json'):
            return jsonify({
                "code": 400,
                "msg": "Cookie文件必须是JSON格式",
                "data": None
            }), 400

        # 获取账号信息
        account_id = request.form.get('id')
        platform = request.form.get('platform')

        if not account_id or not platform:
            return jsonify({
                "code": 400,
                "msg": "缺少账号ID或平台信息",
                "data": None
            }), 400

        # 从数据库获取账号的文件路径
        with sqlite3.connect(Path(BASE_DIR / "db" / "database.db")) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            cursor.execute('SELECT filePath FROM user_info WHERE id = ?', (account_id,))
            result = cursor.fetchone()

        if not result:
            return jsonify({
                "code": 500,
                "msg": "账号不存在",
                "data": None
            }), 404

        # 保存上传的Cookie文件到对应路径
        cookie_file_path = Path(BASE_DIR / "cookiesFile" / result['filePath'])
        cookie_file_path.parent.mkdir(parents=True, exist_ok=True)

        file.save(str(cookie_file_path))

        # 更新数据库中的账号信息（可选，比如更新更新时间）
        # 这里可以根据需要添加额外的处理逻辑

        return jsonify({
            "code": 200,
            "msg": "Cookie文件上传成功",
            "data": None
        }), 200

    except Exception as e:
        print(f"上传Cookie文件时出错: {str(e)}")
        return jsonify({
            "code": 500,
            "msg": f"上传Cookie文件失败: {str(e)}",
            "data": None
        }), 500


# Cookie文件下载API
@app.route('/downloadCookie', methods=['GET'])
def download_cookie():
    try:
        file_path = request.args.get('filePath')
        if not file_path:
            return jsonify({
                "code": 500,
                "msg": "缺少文件路径参数",
                "data": None
            }), 400

        # 验证文件路径的安全性，防止路径遍历攻击
        cookie_file_path = Path(BASE_DIR / "cookiesFile" / file_path).resolve()
        base_path = Path(BASE_DIR / "cookiesFile").resolve()

        if not cookie_file_path.is_relative_to(base_path):
            return jsonify({
                "code": 500,
                "msg": "非法文件路径",
                "data": None
            }), 400

        if not cookie_file_path.exists():
            return jsonify({
                "code": 500,
                "msg": "Cookie文件不存在",
                "data": None
            }), 404

        # 返回文件
        return send_from_directory(
            directory=str(cookie_file_path.parent),
            path=cookie_file_path.name,
            as_attachment=True
        )

    except Exception as e:
        print(f"下载Cookie文件时出错: {str(e)}")
        return jsonify({
            "code": 500,
            "msg": f"下载Cookie文件失败: {str(e)}",
            "data": None
        }), 500


@app.route("/proxyImage", methods=["GET"])
def proxy_image():
    """代理外链封面图，规避 B 站等 CDN 防盗链。"""
    from urllib.parse import urlparse

    import requests as http_requests

    raw_url = (request.args.get("url") or "").strip()
    if not raw_url:
        return jsonify({"code": 400, "msg": "url 不能为空", "data": None}), 400
    try:
        parsed = urlparse(raw_url)
    except Exception:
        return jsonify({"code": 400, "msg": "url 无效", "data": None}), 400
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return jsonify({"code": 400, "msg": "仅支持 http/https 图片地址", "data": None}), 400
    host = parsed.hostname
    if not host:
        return jsonify({"code": 400, "msg": "url 无效", "data": None}), 400
    host = host.lower()
    allowed_suffixes = (".hdslb.com",)
    allowed_exact = {"hdslb.com"}
    if not (host in allowed_exact or any(host.endswith(suf) for suf in allowed_suffixes)):
        return jsonify({"code": 403, "msg": "该图片域名不允许代理", "data": None}), 403

    try:
        upstream = http_requests.get(
            raw_url,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/122.0.0.0 Safari/537.36"
                ),
                "Referer": "https://www.bilibili.com/",
            },
            timeout=20,
            stream=True,
        )
    except Exception as e:
        return jsonify({"code": 502, "msg": f"拉取图片失败: {e}", "data": None}), 502
    if upstream.status_code != 200:
        return jsonify({"code": 502, "msg": f"上游返回 {upstream.status_code}", "data": None}), 502

    content_type = (upstream.headers.get("Content-Type") or "image/jpeg").split(";")[0].strip()
    if not content_type.startswith("image/"):
        return jsonify({"code": 502, "msg": "上游不是图片", "data": None}), 502

    # cap ~5MB
    chunks = []
    total = 0
    for chunk in upstream.iter_content(chunk_size=64 * 1024):
        if not chunk:
            continue
        total += len(chunk)
        if total > 5 * 1024 * 1024:
            return jsonify({"code": 502, "msg": "图片过大", "data": None}), 502
        chunks.append(chunk)
    body = b"".join(chunks)
    return Response(body, status=200, mimetype=content_type, headers={
        "Cache-Control": "public, max-age=86400",
    })


@app.route("/getContentStats", methods=["GET"])
def get_content_stats():
    account_id = request.args.get("accountId", type=int)
    platform = (request.args.get("platform") or "douyin").strip().lower()
    if not account_id:
        return jsonify({"code": 400, "msg": "accountId 不能为空", "data": None}), 400
    if platform not in SUPPORTED_STATS_PLATFORMS:
        return jsonify({"code": 400, "msg": "仅支持 platform=douyin|kuaishou|xiaohongshu|bilibili", "data": None}), 400
    try:
        with sqlite3.connect(_db_path()) as conn:
            payload = _load_stats_payload(conn, platform, account_id)
        return jsonify({"code": 200, "msg": None, "data": payload}), 200
    except Exception as e:
        return jsonify({"code": 500, "msg": f"读取失败: {e}", "data": None}), 500


@app.route("/syncContentStats", methods=["POST"])
def sync_content_stats():
    body = request.get_json(silent=True) or {}
    account_id = body.get("accountId")
    platform = str(body.get("platform") or "douyin").strip().lower()
    try:
        limit = int(body.get("limit") or 5)
    except (TypeError, ValueError):
        return jsonify({"code": 400, "msg": "limit 无效", "data": None}), 400
    try:
        account_id = int(account_id)
    except (TypeError, ValueError):
        return jsonify({"code": 400, "msg": "accountId 无效", "data": None}), 400
    meta = SUPPORTED_STATS_PLATFORMS.get(platform)
    if not meta:
        return jsonify({"code": 400, "msg": "仅支持 platform=douyin|kuaishou|xiaohongshu|bilibili", "data": None}), 400
    if limit < 1 or limit > 20:
        return jsonify({"code": 400, "msg": "limit 需在 1-20", "data": None}), 400

    try:
        with sqlite3.connect(_db_path()) as conn:
            conn.row_factory = sqlite3.Row
            cur = conn.cursor()
            cur.execute("SELECT id, type, filePath FROM user_info WHERE id = ?", (account_id,))
            row = cur.fetchone()
            if not row:
                return jsonify({"code": 404, "msg": "账号不存在", "data": None}), 404
            if int(row["type"]) != meta["type"]:
                return jsonify({"code": 400, "msg": f"该账号不是{meta['label']}账号", "data": None}), 400
            cookie_path = Path(BASE_DIR / "cookiesFile" / row["filePath"])
    except Exception as e:
        return jsonify({"code": 500, "msg": f"查询账号失败: {e}", "data": None}), 500

    try:
        if platform == "douyin":
            items = sync_douyin_content_stats(cookie_path, limit=limit)
        elif platform == "kuaishou":
            items = sync_kuaishou_content_stats(cookie_path, limit=limit)
        elif platform == "xiaohongshu":
            items = sync_xiaohongshu_content_stats(cookie_path, limit=limit)
        else:
            items = sync_bilibili_content_stats(cookie_path, limit=limit)
    except (
        DouyinStatsSyncError,
        KuaishouStatsSyncError,
        XiaohongshuStatsSyncError,
        BilibiliStatsSyncError,
    ) as e:
        return jsonify({"code": e.code, "msg": e.message, "data": None}), e.code
    except Exception as e:
        return jsonify({"code": 500, "msg": f"同步失败: {e}", "data": None}), 500

    synced_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        with sqlite3.connect(_db_path()) as conn:
            replace_account_stats(
                conn,
                platform=platform,
                account_id=account_id,
                items=items,
                synced_at=synced_at,
            )
            payload = _load_stats_payload(conn, platform, account_id)
        return jsonify({"code": 200, "msg": "同步成功", "data": payload}), 200
    except Exception as e:
        return jsonify({"code": 500, "msg": f"写入失败: {e}", "data": None}), 500


@app.route("/pushContentStatsToDingTalk", methods=["POST"])
def push_content_stats_to_dingtalk():
    body = request.get_json(silent=True) or {}
    webhook = _dingtalk_webhook_url()
    if not webhook:
        return jsonify({"code": 400, "msg": "未配置 DINGTALK_WEBHOOK_URL", "data": None}), 400

    raw_accounts = body.get("accounts")
    targets = []
    if isinstance(raw_accounts, list) and raw_accounts:
        for entry in raw_accounts:
            if not isinstance(entry, dict):
                return jsonify({"code": 400, "msg": "accounts 项无效", "data": None}), 400
            platform = str(entry.get("platform") or "").strip().lower()
            try:
                account_id = int(entry.get("accountId"))
            except (TypeError, ValueError):
                return jsonify({"code": 400, "msg": "accountId 无效", "data": None}), 400
            if platform not in SUPPORTED_STATS_PLATFORMS:
                return jsonify(
                    {
                        "code": 400,
                        "msg": "仅支持 platform=douyin|kuaishou|xiaohongshu|bilibili",
                        "data": None,
                    }
                ), 400
            targets.append({"accountId": account_id, "platform": platform})
    else:
        platform = str(body.get("platform") or "douyin").strip().lower()
        try:
            account_id = int(body.get("accountId"))
        except (TypeError, ValueError):
            return jsonify({"code": 400, "msg": "accountId 无效", "data": None}), 400
        if platform not in SUPPORTED_STATS_PLATFORMS:
            return jsonify(
                {
                    "code": 400,
                    "msg": "仅支持 platform=douyin|kuaishou|xiaohongshu|bilibili",
                    "data": None,
                }
            ), 400
        targets.append({"accountId": account_id, "platform": platform})

    # de-dupe while preserving order
    seen = set()
    unique_targets = []
    for t in targets:
        key = (t["platform"], t["accountId"])
        if key in seen:
            continue
        seen.add(key)
        unique_targets.append(t)
    targets = unique_targets

    if not targets:
        return jsonify({"code": 400, "msg": "请选择账号", "data": None}), 400
    if len(targets) > 20:
        return jsonify({"code": 400, "msg": "一次最多推送 20 个账号", "data": None}), 400

    sections = []
    skipped = []
    try:
        with sqlite3.connect(_db_path()) as conn:
            conn.row_factory = sqlite3.Row
            cur = conn.cursor()
            for t in targets:
                platform = t["platform"]
                account_id = t["accountId"]
                meta = SUPPORTED_STATS_PLATFORMS[platform]
                cur.execute(
                    "SELECT id, type, userName FROM user_info WHERE id = ?",
                    (account_id,),
                )
                row = cur.fetchone()
                if not row:
                    skipped.append({"accountId": account_id, "platform": platform, "reason": "账号不存在"})
                    continue
                if int(row["type"]) != meta["type"]:
                    skipped.append(
                        {
                            "accountId": account_id,
                            "platform": platform,
                            "reason": f"不是{meta['label']}账号",
                        }
                    )
                    continue
                payload = _load_stats_payload(conn, platform, account_id)
                items = payload.get("items") or []
                if not items:
                    skipped.append(
                        {
                            "accountId": account_id,
                            "platform": platform,
                            "accountName": row["userName"] or str(account_id),
                            "reason": "尚未同步",
                        }
                    )
                    continue
                sections.append(
                    {
                        "platform_label": meta["label"],
                        "account_name": row["userName"] or str(account_id),
                        "last_synced_at": payload.get("lastSyncedAt"),
                        "items": items,
                        "accountId": account_id,
                        "platform": platform,
                    }
                )
    except Exception as e:
        return jsonify({"code": 500, "msg": f"读取失败: {e}", "data": None}), 500

    if not sections:
        return jsonify(
            {
                "code": 400,
                "msg": "所选账号均无已同步数据，请先同步",
                "data": {"skipped": skipped},
            }
        ), 400

    try:
        title, text = format_multi_account_stats_markdown(
            sections=sections,
            rehost_covers=_dingtalk_rehost_covers(),
            include_covers=_dingtalk_push_covers(),
        )
        send_markdown(
            webhook_url=webhook,
            secret=_dingtalk_secret(),
            title=title,
            text=text,
        )
    except DingTalkPushError as e:
        return jsonify({"code": e.code, "msg": e.message, "data": None}), e.code
    except Exception as e:
        return jsonify({"code": 502, "msg": f"推送失败: {e}", "data": None}), 502

    item_count = sum(len(s["items"]) for s in sections)
    return jsonify(
        {
            "code": 200,
            "msg": "推送成功",
            "data": {
                "accountCount": len(sections),
                "itemCount": item_count,
                "skipped": skipped,
            },
        }
    ), 200


# 包装函数：在线程中运行异步函数
def run_async_function(type,id,status_queue):
    print(f"🧵 登录线程启动: type={type}, id={id}", flush=True)
    try:
        match str(type):
            case '1':
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                loop.run_until_complete(xiaohongshu_cookie_gen(id, status_queue))
                loop.close()
            case '2':
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                loop.run_until_complete(get_tencent_cookie(id,status_queue))
                loop.close()
            case '3':
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                loop.run_until_complete(douyin_cookie_gen(id,status_queue))
                loop.close()
            case '4':
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                loop.run_until_complete(get_ks_cookie(id,status_queue))
                loop.close()
            case '5':
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                loop.run_until_complete(baijiahao_cookie_gen(id, status_queue))
                loop.close()
            case '6':
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                loop.run_until_complete(bilibili_cookie_gen(id, status_queue))
                loop.close()
            case '7':
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                loop.run_until_complete(toutiao_cookie_gen(id, status_queue))
                loop.close()
            case '8':
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                loop.run_until_complete(sohu_cookie_gen(id, status_queue))
                loop.close()
            case '9':
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                loop.run_until_complete(zhihu_cookie_gen(id, status_queue))
                loop.close()
            case '10':
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                loop.run_until_complete(tieba_cookie_gen(id, status_queue))
                loop.close()
            case '11':
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                loop.run_until_complete(weibo_cookie_gen(id, status_queue))
                loop.close()
            case '12':
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                loop.run_until_complete(wechat_mp_cookie_gen(id, status_queue))
                loop.close()
            case '13':
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                loop.run_until_complete(wangyi_cookie_gen(id, status_queue))
                loop.close()
            case '14':
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                loop.run_until_complete(dayu_cookie_gen(id, status_queue))
                loop.close()
            case '15':
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                loop.run_until_complete(qiehao_cookie_gen(id, status_queue))
                loop.close()
            case _:
                print(f"❌ 不支持的登录平台类型: {type}", flush=True)
                status_queue.put("500")
    except Exception as e:
        print(f"❌ 登录线程异常 type={type}, id={id}: {e}", flush=True)
        import traceback
        traceback.print_exc()
        try:
            status_queue.put("500")
        except Exception:
            pass

# SSE 流生成器函数
def sse_stream(status_queue):
    while True:
        if not status_queue.empty():
            msg = status_queue.get()
            yield f"data: {msg}\n\n"
        else:
            # 避免 CPU 占满
            time.sleep(0.1)


from sau_routes_kb import create_kb_blueprint
app.register_blueprint(create_kb_blueprint(_db_path, postVideo))

if __name__ == '__main__':
    app.run(host='0.0.0.0' ,port=5409)
