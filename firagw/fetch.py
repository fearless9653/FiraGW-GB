# -*- coding: utf-8 -*-
"""从 GitHub 稳定 Release 或固定 pin 归档下载并解出配置中指定的字体资产。"""

from __future__ import annotations

import json
import os
import re
import ssl
import tarfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Optional

from firagw.config import Config, ConfigError
from firagw.util import strip_version_prefix

API_ROOT = "https://api.github.com"
USER_AGENT = "FiraGW-GB-font-merge (https://github.com; local/CI font overlay)"
DEFAULT_REJECT_TAG = r"(?i)(^|[-._])(rc|pre|alpha|beta|nightly|snapshot)([-._]|$)"


class FetchError(RuntimeError):
    pass


def _token() -> Optional[str]:
    return os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or None


def _headers(accept: str = "application/vnd.github+json") -> dict:
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": accept,
        "X-GitHub-Api-Version": "2022-11-28",
    }
    token = _token()
    if token:
        headers["Authorization"] = "Bearer %s" % token
    return headers


def _urlopen(url: str, accept: str = "application/vnd.github+json"):
    req = urllib.request.Request(url, headers=_headers(accept))
    context = ssl.create_default_context()
    return urllib.request.urlopen(req, context=context, timeout=120)


def _get_json(url: str):
    try:
        with _urlopen(url) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:500]
        raise FetchError("请求 GitHub API 失败 %s：HTTP %s\n%s" % (url, exc.code, body)) from exc
    except urllib.error.URLError as exc:
        raise FetchError("请求 GitHub API 失败 %s：%s" % (url, exc.reason)) from exc


def _download(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".partial")
    try:
        with _urlopen(url, accept="application/octet-stream") as resp, tmp.open("wb") as fh:
            while True:
                chunk = resp.read(1024 * 256)
                if not chunk:
                    break
                fh.write(chunk)
        tmp.replace(dest)
    except Exception:
        if tmp.exists():
            tmp.unlink()
        raise


def _expand(pattern: str, version: str, weight: str) -> str:
    return pattern.format(version=version, weight=weight, tag=version)


def _glob_to_regex(pattern: str) -> str:
    """将路径 glob 转为正则。** 表示零或多级目录（可位于根下，不必再有前缀目录）。"""
    out = []
    i = 0
    n = len(pattern)
    while i < n:
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern[i:i + 2] == "**" and i + 2 == n:
            out.append(".*")
            i += 2
        elif pattern[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pattern[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    return "".join(out)


def _path_glob_match(name: str, pattern: str) -> bool:
    name = name.replace("\\", "/").lstrip("/")
    pattern = pattern.replace("\\", "/").lstrip("/")
    if not pattern:
        return not name
    return re.fullmatch(_glob_to_regex(pattern), name) is not None


def _fnmatch_any(name: str, patterns) -> bool:
    if not patterns:
        return False
    if isinstance(patterns, str):
        patterns = [patterns]
    name = name.replace("\\", "/").lstrip("/")
    base = name.rsplit("/", 1)[-1]
    for pat in patterns:
        pat = pat.replace("\\", "/").lstrip("/")
        if _path_glob_match(name, pat) or _path_glob_match(base, pat):
            return True
    return False


def _is_stable(release: dict, reject_pattern: str) -> bool:
    if release.get("draft") or release.get("prerelease"):
        return False
    tag = release.get("tag_name") or ""
    if reject_pattern and re.search(reject_pattern, tag):
        return False
    return True


def list_releases(repo: str, pages: int = 5) -> list:
    out = []
    for page in range(1, pages + 1):
        batch = _get_json("%s/repos/%s/releases?per_page=30&page=%d" % (API_ROOT, repo, page))
        if not batch:
            break
        out.extend(batch)
        if len(batch) < 30:
            break
    return out


def get_release_by_tag(repo: str, tag: str) -> dict:
    return _get_json("%s/repos/%s/releases/tags/%s" % (API_ROOT, repo, tag))


def latest_stable(repo: str, reject_pattern: str, require_stable: bool = True) -> dict:
    releases = list_releases(repo)
    if not releases:
        raise FetchError("仓库 %s 没有任何 GitHub Release" % repo)
    if require_stable:
        for rel in releases:
            if _is_stable(rel, reject_pattern):
                return rel
        raise FetchError("仓库 %s 没有找到稳定 Release（已排除 draft / prerelease / 预发布 tag）" % repo)
    return releases[0]


def resolve_release(repo: str, tag: Optional[str], reject_pattern: str, require_stable: bool) -> dict:
    if tag:
        release = get_release_by_tag(repo, tag)
        if require_stable and not _is_stable(release, reject_pattern):
            raise FetchError(
                "指定的 tag %s 不是稳定 Release（draft=%s prerelease=%s）。"
                "若确实要使用，请在配置中关闭 stable_only，或改选稳定 tag。"
                % (tag, release.get("draft"), release.get("prerelease"))
            )
        return release
    return latest_stable(repo, reject_pattern, require_stable=require_stable)


def _asset_rules(src: dict) -> list:
    release_cfg = src.get("release") or {}
    rules = release_cfg.get("assets")
    if not rules:
        raise ConfigError("缺少 release.assets 匹配规则")
    if isinstance(rules, dict):
        rules = [rules]
    return list(rules)


def _pin_cfg(src: dict) -> Optional[dict]:
    pin = src.get("pin")
    if not pin:
        return None
    if not isinstance(pin, dict):
        raise ConfigError("pin 必须是映射，需包含 version 与 ref")
    version = str(pin.get("version") or "").strip()
    ref = str(pin.get("ref") or "").strip()
    if not version or not ref:
        raise ConfigError("pin.version 与 pin.ref 不能为空")
    return pin


def _pin_archive_url(src: dict, pin: dict) -> str:
    repo = src["github"]
    ref = str(pin["ref"]).strip()
    version = strip_version_prefix(str(pin["version"]))
    tpl = pin.get("archive_url") or "https://github.com/{github}/archive/{ref}.zip"
    return str(tpl).format(github=repo, repo=repo, ref=ref, version=version)


def _pin_page_url(src: dict, pin: dict) -> str:
    repo = src["github"]
    ref = str(pin["ref"]).strip()
    return "https://github.com/%s/tree/%s" % (repo, ref)


def _match_asset(assets: list, rule: dict, version: str, weight: str):
    names = rule.get("name")
    if isinstance(names, str):
        names = [names]
    patterns = [_expand(p, version, weight) for p in (names or [])]
    exclude = rule.get("exclude") or []
    if isinstance(exclude, str):
        exclude = [exclude]
    exclude = [_expand(p, version, weight) for p in exclude]
    hits = []
    for asset in assets:
        name = asset.get("name") or ""
        if patterns and not _fnmatch_any(name, patterns):
            continue
        if _fnmatch_any(name, exclude):
            continue
        hits.append(asset)
    return hits


def _iter_archive_names(archive: Path) -> list:
    name = archive.name.lower()
    if name.endswith(".zip"):
        with zipfile.ZipFile(archive) as zf:
            return zf.namelist()
    if name.endswith(".tar.gz") or name.endswith(".tgz") or name.endswith(".tar"):
        with tarfile.open(archive) as tf:
            return [m.name for m in tf.getmembers() if m.isfile()]
    raise FetchError("不支持的归档格式：%s" % archive)


def _extract_member(archive: Path, member: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    name = archive.name.lower()
    if name.endswith(".zip"):
        with zipfile.ZipFile(archive) as zf:
            with zf.open(member) as src, dest.open("wb") as out:
                out.write(src.read())
        return
    if name.endswith(".tar.gz") or name.endswith(".tgz") or name.endswith(".tar"):
        with tarfile.open(archive) as tf:
            extracted = tf.extractfile(member)
            if extracted is None:
                raise FetchError("无法从归档中读取 %s" % member)
            with dest.open("wb") as out:
                out.write(extracted.read())
        return
    raise FetchError("不支持的归档格式：%s" % archive)


def _match_inner(names: list, rule: dict, version: str, weight: str) -> list:
    inners = rule.get("inner") or rule.get("member") or rule.get("inner_path")
    if isinstance(inners, str):
        inners = [inners]
    if not inners:
        raise FetchError("归档规则缺少 inner / member 路径模式")
    patterns = [_expand(p, version, weight).replace("\\", "/") for p in inners]
    exclude = rule.get("inner_exclude") or []
    if isinstance(exclude, str):
        exclude = [exclude]
    exclude = [_expand(p, version, weight) for p in exclude]
    hits = []
    for name in names:
        norm = name.replace("\\", "/")
        if _fnmatch_any(norm, exclude):
            continue
        if _fnmatch_any(norm, patterns):
            hits.append(name)
    return hits


def _pick_from_archive(archive: Path, rules: list, version: str, weight: str, cache_dir: Path) -> Path:
    """从已下载的仓库/发行归档中按 release.assets 的 archive 规则解出某个字重。"""
    attempted = []
    names = None
    for rule in rules:
        kind = (rule.get("kind") or rule.get("type") or "file").lower()
        attempted.append("%s inner=%s" % (kind, rule.get("inner") or rule.get("member")))
        if kind not in ("zip", "archive", "tar", "tarball"):
            continue
        if names is None:
            names = _iter_archive_names(archive)
        members = _match_inner(names, rule, version, weight)
        if len(members) == 0:
            continue
        if len(members) > 1:
            raise FetchError(
                "归档 %s 中字重 %s 匹配到多个内部文件，请收紧 inner 模式：%s"
                % (archive.name, weight, members)
            )
        dest = cache_dir / "extracted" / weight / Path(members[0]).name
        if not dest.is_file():
            _extract_member(archive, members[0], dest)
        return dest
    raise FetchError(
        "无法为字重 %s 从归档 %s 解出字体。已尝试：\n- %s\n"
        "请检查配置中的 release.assets.inner / inner_exclude。"
        % (weight, archive.name, "\n- ".join(attempted))
    )


def _pick_for_weight(release: dict, rules: list, version: str, weight: str, cache_dir: Path) -> Path:
    assets = release.get("assets") or []
    attempted = []
    for rule in rules:
        kind = (rule.get("kind") or rule.get("type") or "file").lower()
        hits = _match_asset(assets, rule, version, weight)
        attempted.append("%s kind=%s name=%s hits=%s" % (
            kind, kind, rule.get("name"), [a.get("name") for a in hits]
        ))
        if kind in ("file", "ttf", "otf"):
            if len(hits) == 1:
                asset = hits[0]
                dest = cache_dir / asset["name"]
                if not dest.is_file():
                    print("下载", asset["browser_download_url"])
                    _download(asset["browser_download_url"], dest)
                return dest
            if len(hits) > 1:
                raise FetchError(
                    "字重 %s 匹配到多个资产，规则过于宽泛：%s"
                    % (weight, [a.get("name") for a in hits])
                )
            continue
        if kind in ("zip", "archive", "tar", "tarball"):
            if len(hits) == 0:
                continue
            if len(hits) > 1:
                raise FetchError(
                    "字重 %s 匹配到多个归档，请收紧 name 模式：%s"
                    % (weight, [a.get("name") for a in hits])
                )
            asset = hits[0]
            archive = cache_dir / "archives" / asset["name"]
            if not archive.is_file():
                print("下载", asset["browser_download_url"])
                _download(asset["browser_download_url"], archive)
            members = _match_inner(_iter_archive_names(archive), rule, version, weight)
            if len(members) == 0:
                raise FetchError(
                    "归档 %s 中找不到字重 %s 的内部路径（inner=%s）。上游资产结构可能已变化。"
                    % (asset["name"], weight, rule.get("inner") or rule.get("member"))
                )
            if len(members) > 1:
                raise FetchError(
                    "归档 %s 中字重 %s 匹配到多个内部文件，请收紧 inner 模式：%s"
                    % (asset["name"], weight, members)
                )
            dest = cache_dir / "extracted" / weight / Path(members[0]).name
            if not dest.is_file():
                _extract_member(archive, members[0], dest)
            return dest
        raise FetchError("未知的资产 kind：%s" % kind)
    raise FetchError(
        "无法为字重 %s 匹配到上游资产。已尝试：\n- %s\n"
        "可用资产：%s\n若上游更名或打包方式变化，请更新配置中的 release.assets。"
        % (weight, "\n- ".join(attempted), [a.get("name") for a in assets])
    )


def _resolve_pin_meta(cfg: Config, role: str) -> dict:
    src = cfg.source(role)
    pin = _pin_cfg(src)
    assert pin is not None
    repo = src["github"]
    version = strip_version_prefix(str(pin["version"]))
    ref = str(pin["ref"]).strip()
    return {
        "role": role,
        "repo": repo,
        "tag": ref,
        "version": version,
        "url": _pin_page_url(src, pin),
        "name": "pin %s @ %s" % (version, ref),
        "pin": True,
        "ref": ref,
    }


def resolve_source_version(cfg: Config, role: str, tag: Optional[str] = None) -> dict:
    """只解析上游版本号：存在 pin 时直接返回固定 version/ref，不调用 releases API。"""
    src = cfg.source(role)
    pin = _pin_cfg(src)
    if pin is not None:
        if tag:
            print("注意：%s 已配置 pin，忽略传入的 tag %s" % (role, tag))
        return _resolve_pin_meta(cfg, role)
    repo = src["github"]
    release_cfg = src.get("release") or {}
    require_stable = bool(release_cfg.get("stable_only", True))
    reject_pattern = release_cfg.get("reject_tag_pattern", DEFAULT_REJECT_TAG) or ""
    release = resolve_release(repo, tag, reject_pattern, require_stable)
    release_tag = release["tag_name"]
    version = strip_version_prefix(release_tag)
    html_url = release.get("html_url") or ("https://github.com/%s/releases/tag/%s" % (repo, release_tag))
    return {
        "role": role,
        "repo": repo,
        "tag": release_tag,
        "version": version,
        "url": html_url,
        "name": release.get("name") or release_tag,
    }


def _fetch_pinned(cfg: Config, role: str, cache_root: Path) -> dict:
    src = cfg.source(role)
    pin = _pin_cfg(src)
    assert pin is not None
    meta = _resolve_pin_meta(cfg, role)
    version = meta["version"]
    ref = meta["ref"]
    repo = meta["repo"]
    archive_url = _pin_archive_url(src, pin)
    cache_dir = Path(cache_root) / repo.replace("/", "_") / ("pin-%s-%s" % (version, ref[:12]))
    cache_dir.mkdir(parents=True, exist_ok=True)
    archive = cache_dir / "archives" / ("%s-%s.zip" % (repo.split("/")[-1], ref[:12]))
    if not archive.is_file():
        print("下载 pin 归档", archive_url)
        _download(archive_url, archive)
    else:
        print("使用缓存 pin 归档", archive)
    rules = _asset_rules(src)
    files = {}
    for row in cfg.weights():
        weight = row["name"]
        files[weight] = str(_pick_from_archive(archive, rules, version, weight, cache_dir))
        print("  %s -> %s" % (weight, files[weight]))
    meta.update({
        "files": files,
        "cache_dir": str(cache_dir),
        "archive_url": archive_url,
    })
    return meta


def fetch_source(
    cfg: Config,
    role: str,
    cache_root: Path,
    tag: Optional[str] = None,
) -> dict:
    src = cfg.source(role)
    repo = src["github"]
    pin = _pin_cfg(src)
    if pin is not None:
        print("解析 %s 上游 %s（固定 pin，不查询 Release）..." % (role, repo))
        if tag:
            print("注意：%s 已配置 pin，忽略传入的 tag %s" % (role, tag))
        return _fetch_pinned(cfg, role, cache_root)

    release_cfg = src.get("release") or {}
    require_stable = bool(release_cfg.get("stable_only", True))
    reject_pattern = release_cfg.get("reject_tag_pattern", DEFAULT_REJECT_TAG) or ""
    print("解析 %s 上游 %s ..." % (role, repo))
    release = resolve_release(repo, tag, reject_pattern, require_stable)
    release_tag = release["tag_name"]
    version = strip_version_prefix(release_tag)
    html_url = release.get("html_url") or ("https://github.com/%s/releases/tag/%s" % (repo, release_tag))
    cache_dir = Path(cache_root) / repo.replace("/", "_") / release_tag
    cache_dir.mkdir(parents=True, exist_ok=True)
    rules = _asset_rules(src)
    files = {}
    for row in cfg.weights():
        weight = row["name"]
        files[weight] = str(_pick_for_weight(release, rules, version, weight, cache_dir))
        print("  %s -> %s" % (weight, files[weight]))
    return {
        "role": role,
        "repo": repo,
        "tag": release_tag,
        "version": version,
        "url": html_url,
        "name": release.get("name") or release_tag,
        "files": files,
        "cache_dir": str(cache_dir),
    }


def write_manifest(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
