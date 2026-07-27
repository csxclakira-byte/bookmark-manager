"""CLI 层：Typer 命令定义、参数转换、Rich 输出。

业务逻辑全部委托给服务层，这里只做参数解析与展示。
"""

from __future__ import annotations

import webbrowser
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.table import Table

from .config import resolve_db_path
from .db import connect
from . import interactive
from .services import (
    BookmarkService,
    ExportService,
    SearchService,
    StatsService,
    TagService,
    backup_service,
)

app = typer.Typer(help="命令行书签管理器：抓取元数据、标签分类、全文搜索、Markdown 导出")
tag_app = typer.Typer(help="标签管理")
app.add_typer(tag_app, name="tag")
console = Console()

DbOption = typer.Option(None, "--db", help="数据库文件路径（默认 ~/.bookmark-manager/bookmarks.db）")


def _services(db: str | None):
    conn = connect(resolve_db_path(db))
    return (
        conn,
        BookmarkService(conn),
        TagService(conn),
        SearchService(conn),
        ExportService(conn),
    )


def _parse_tags(raw: str | None) -> list[str]:
    if not raw:
        return []
    return [t for t in (x.strip() for x in raw.split(",")) if t]


def _interactive_flow(bookmarks, bm_svc: BookmarkService) -> None:
    """-i 交互模式：选择书签 → 操作菜单 → 执行。

    非 TTY 环境（管道/脚本）降级为普通表格输出，保证可脚本化。
    """
    if not interactive.stdin_is_tty():
        console.print("[yellow]非交互终端，忽略 -i 选项[/]")
        _render_table(bookmarks)
        return
    if not bookmarks:
        console.print("[yellow]没有可选择的书签[/]")
        return

    bm = interactive.pick_bookmark(bookmarks)
    if bm is None:
        console.print("[dim]已取消[/]")
        return

    action = interactive.pick_action()
    if action == "show":
        console.print(f"[bold cyan]#{bm.id}[/] [bold]{bm.title}[/]\n[blue]{bm.url}[/]")
        if bm.description:
            console.print(bm.description)
        console.print(f"标签：{', '.join(bm.tags) or '-'}  状态：{bm.fetch_status}  添加：{bm.created_at}")
    elif action == "open":
        import webbrowser as _wb

        _wb.open(bm.url)
        console.print(f"[green]已在浏览器打开[/] {bm.url}")
    elif action == "edit_tags":
        if interactive.HAS_QUESTIONARY:
            raw = interactive.questionary.text(
                "新标签（逗号分隔，整体替换）", default=", ".join(bm.tags)
            ).ask()
        else:
            raw = input(f"新标签（逗号分隔，当前：{', '.join(bm.tags)}）：")
        if raw is not None:
            updated = bm_svc.update(bm.id, tags=_parse_tags(raw))
            console.print(f"[green]✓ 已更新标签[/] → {', '.join(updated.tags) or '-'}")
    elif action == "delete":
        if typer.confirm(f"确认删除 #{bm.id} {bm.title}？"):
            bm_svc.delete(bm.id)
            console.print(f"[green]✓ 已删除[/] #{bm.id}")
    else:
        console.print("[dim]已取消[/]")


def _render_table(bookmarks, show_content: bool = False) -> None:
    table = Table(show_lines=False)
    table.add_column("ID", style="cyan", no_wrap=True)
    table.add_column("标题", overflow="fold")
    table.add_column("URL", style="blue", overflow="fold")
    table.add_column("标签", style="green")
    table.add_column("状态")
    table.add_column("添加时间", no_wrap=True)
    status_style = {"ok": "[green]ok[/]", "failed": "[red]failed[/]", "pending": "[yellow]pending[/]"}
    for bm in bookmarks:
        table.add_row(
            str(bm.id),
            bm.title,
            bm.url,
            ", ".join(bm.tags),
            status_style.get(bm.fetch_status, bm.fetch_status),
            bm.created_at[:10],
        )
    console.print(table)
    console.print(f"共 {len(bookmarks)} 条")


# ---------------- add ----------------

@app.command()
def add(
    url: str = typer.Argument(..., help="要收藏的 URL"),
    tags: Optional[str] = typer.Option(None, "-t", "--tags", help="逗号分隔的标签，如 \"python,async\""),
    note: Optional[str] = typer.Option(None, "-n", "--note", help="备注"),
    no_fetch: bool = typer.Option(False, "--no-fetch", help="跳过抓取，仅保存 URL"),
    no_content: bool = typer.Option(False, "--no-content", help="只抓标题/描述，不存正文"),
    timeout: float = typer.Option(10.0, "--timeout", help="抓取超时秒数"),
    db: Optional[str] = DbOption,
):
    """添加书签并自动抓取标题和描述。"""
    _, bm_svc, _, _, _ = _services(db)
    try:
        with console.status(f"抓取 {url} ...", spinner="dots") if not no_fetch else _null_ctx():
            bm, fetched = bm_svc.add(
                url,
                tags=_parse_tags(tags),
                note=note or "",
                fetch_metadata=not no_fetch,
                with_content=not no_content,
                timeout=timeout,
            )
    except ValueError as exc:
        console.print(f"[red]{exc}[/]")
        raise typer.Exit(code=1)

    if no_fetch:
        console.print(f"[yellow]已保存（未抓取）[/] #{bm.id} {bm.url}")
    elif fetched:
        console.print(f"[green]✓[/] #{bm.id} {bm.title}")
        if bm.description:
            console.print(f"  {bm.description[:100]}")
    else:
        console.print(f"[yellow]⚠ 抓取失败，已保存 URL，可稍后 bm refetch {bm.id}[/]")
    if bm.tags:
        console.print(f"  标签：{', '.join(bm.tags)}")


# ---------------- list / search / show ----------------

@app.command("list")
def list_cmd(
    tag: Optional[str] = typer.Option(None, "-t", "--tag", help="按标签筛选"),
    sort: str = typer.Option("time", "--sort", help="排序：time | title"),
    limit: int = typer.Option(50, "--limit", help="最多显示条数"),
    since: Optional[str] = typer.Option(None, "--since", help="起始日期，如 2026-07-01"),
    before: Optional[str] = typer.Option(None, "--before", help="截止日期，如 2026-07-24"),
    interactive_mode: bool = typer.Option(False, "-i", "--interactive", help="交互式选择与操作"),
    db: Optional[str] = DbOption,
):
    """列出书签。"""
    _, bm_svc, _, _, _ = _services(db)
    try:
        bms = bm_svc.list(tag=tag, sort=sort, limit=limit, since=since, before=before)
    except ValueError as exc:
        console.print(f"[red]{exc}[/]")
        raise typer.Exit(code=1)
    if interactive_mode:
        _interactive_flow(bms, bm_svc)
    else:
        _render_table(bms)


@app.command()
def search(
    keyword: str = typer.Argument(..., help="搜索关键词"),
    tag: Optional[str] = typer.Option(None, "-t", "--tag", help="限定标签"),
    limit: int = typer.Option(20, "--limit"),
    since: Optional[str] = typer.Option(None, "--since", help="起始日期，如 2026-07-01"),
    before: Optional[str] = typer.Option(None, "--before", help="截止日期，如 2026-07-24"),
    interactive_mode: bool = typer.Option(False, "-i", "--interactive", help="交互式选择与操作"),
    db: Optional[str] = DbOption,
):
    """全文搜索标题、描述、正文内容。"""
    _, bm_svc, _, search_svc, _ = _services(db)
    try:
        results = search_svc.search(keyword, tag=tag, limit=limit, since=since, before=before)
    except ValueError as exc:
        console.print(f"[red]{exc}[/]")
        raise typer.Exit(code=1)
    if not results:
        console.print("[yellow]没有匹配的书签[/]")
        return
    if interactive_mode:
        _interactive_flow(results, bm_svc)
    else:
        _render_table(results)


@app.command()
def show(bookmark_id: int = typer.Argument(...), db: Optional[str] = DbOption):
    """查看书签详情。"""
    _, bm_svc, _, _, _ = _services(db)
    bm = bm_svc.get(bookmark_id)
    if bm is None:
        console.print(f"[red]书签 #{bookmark_id} 不存在[/]")
        raise typer.Exit(code=1)
    console.print(f"[bold cyan]#{bm.id}[/] [bold]{bm.title}[/]")
    console.print(f"[blue]{bm.url}[/]")
    if bm.description:
        console.print(f"\n{bm.description}")
    console.print(f"\n标签：{', '.join(bm.tags) or '-'}  状态：{bm.fetch_status}")
    console.print(f"添加：{bm.created_at}  更新：{bm.updated_at}")
    if bm.note:
        console.print(f"备注：{bm.note}")
    if bm.content:
        console.print(f"\n[dim]正文摘要（前 200 字）：{bm.content[:200]}…[/]")


# ---------------- edit / delete / refetch / open ----------------

@app.command()
def edit(
    bookmark_id: int = typer.Argument(...),
    title: Optional[str] = typer.Option(None, "--title"),
    description: Optional[str] = typer.Option(None, "--desc"),
    note: Optional[str] = typer.Option(None, "-n", "--note"),
    tags: Optional[str] = typer.Option(None, "-t", "--tags", help="整体替换标签集"),
    db: Optional[str] = DbOption,
):
    """编辑书签的标题/描述/备注/标签。"""
    _, bm_svc, _, _, _ = _services(db)
    bm = bm_svc.update(
        bookmark_id,
        title=title,
        description=description,
        note=note,
        tags=_parse_tags(tags) if tags is not None else None,
    )
    if bm is None:
        console.print(f"[red]书签 #{bookmark_id} 不存在[/]")
        raise typer.Exit(code=1)
    console.print(f"[green]✓ 已更新[/] #{bm.id} {bm.title}")


@app.command()
def delete(
    bookmark_id: int = typer.Argument(...),
    yes: bool = typer.Option(False, "-y", "--yes", help="跳过确认"),
    db: Optional[str] = DbOption,
):
    """删除书签（需确认）。"""
    _, bm_svc, _, _, _ = _services(db)
    bm = bm_svc.get(bookmark_id)
    if bm is None:
        console.print(f"[red]书签 #{bookmark_id} 不存在[/]")
        raise typer.Exit(code=1)
    if not yes:
        typer.confirm(f"确认删除 #{bm.id} {bm.title}？", abort=True)
    bm_svc.delete(bookmark_id)
    console.print(f"[green]✓ 已删除[/] #{bookmark_id}")


@app.command()
def refetch(
    bookmark_id: Optional[int] = typer.Argument(None, help="书签 ID；与 --all-failed 二选一"),
    all_failed: bool = typer.Option(False, "--all-failed", help="批量重试所有抓取失败的书签"),
    workers: int = typer.Option(8, "--workers", help="批量模式的并发线程数"),
    timeout: float = typer.Option(10.0, "--timeout", help="单个 URL 抓取超时秒数"),
    db: Optional[str] = DbOption,
):
    """重新抓取书签元数据（失败重试）。"""
    _, bm_svc, _, _, _ = _services(db)

    if all_failed:
        with console.status("批量重试中...", spinner="dots") as status:
            def _progress(done: int, total: int) -> None:
                status.update(f"重试中… {done}/{total}")

            total, ok = bm_svc.refetch_all_failed(
                max_workers=workers, timeout=timeout, on_progress=_progress
            )
        if total == 0:
            console.print("[green]没有抓取失败的书签[/]")
        else:
            console.print(f"[green]✓ 重试 {total} 条：成功 {ok} 条，仍失败 {total - ok} 条[/]")
        return

    if bookmark_id is None:
        console.print("[red]请指定书签 ID，或使用 --all-failed 批量重试[/]")
        raise typer.Exit(code=1)
    with console.status("重新抓取中...", spinner="dots"):
        bm = bm_svc.refetch(bookmark_id, timeout=timeout)
    if bm is None:
        console.print(f"[red]书签 #{bookmark_id} 不存在[/]")
        raise typer.Exit(code=1)
    if bm.fetch_status == "ok":
        console.print(f"[green]✓ 抓取成功[/] #{bm.id} {bm.title}")
    else:
        console.print(f"[red]✗ 抓取仍然失败[/] #{bm.id} {bm.url}")


@app.command("open")
def open_cmd(bookmark_id: int = typer.Argument(...), db: Optional[str] = DbOption):
    """在默认浏览器中打开书签。"""
    _, bm_svc, _, _, _ = _services(db)
    bm = bm_svc.get(bookmark_id)
    if bm is None:
        console.print(f"[red]书签 #{bookmark_id} 不存在[/]")
        raise typer.Exit(code=1)
    webbrowser.open(bm.url)
    console.print(f"[green]已在浏览器打开[/] {bm.url}")


# ---------------- tag 子命令 ----------------

@tag_app.command("list")
def tag_list(db: Optional[str] = DbOption):
    """列出所有标签及书签数。"""
    _, _, tag_svc, _, _ = _services(db)
    rows = tag_svc.list_all()
    if not rows:
        console.print("[yellow]还没有标签[/]")
        return
    table = Table()
    table.add_column("标签", style="green")
    table.add_column("书签数", justify="right")
    for name, cnt in rows:
        table.add_row(name, str(cnt))
    console.print(table)


@tag_app.command("rename")
def tag_rename(
    old: str = typer.Argument(...),
    new: str = typer.Argument(...),
    db: Optional[str] = DbOption,
):
    """重命名标签（新名已存在时合并）。"""
    _, _, tag_svc, _, _ = _services(db)
    if tag_svc.rename(old, new):
        console.print(f"[green]✓ {old} → {new}[/]")
    else:
        console.print(f"[red]标签 {old} 不存在[/]")
        raise typer.Exit(code=1)


@tag_app.command("split")
def tag_split(
    name: str = typer.Argument(..., help="含 / 的组合标签名，如 \"python/异步\""),
    db: Optional[str] = DbOption,
):
    """把含 / 的组合标签拆分为多个独立标签（v1.0 导入数据的迁移工具）。"""
    _, _, tag_svc, _, _ = _services(db)
    result = tag_svc.split_tag(name)
    if result is None:
        console.print(f"[red]标签 {name} 不存在，或不包含 '/'[/]")
        raise typer.Exit(code=1)
    count, parts = result
    console.print(f"[green]✓ {name} → {', '.join(parts)}（影响 {count} 条书签）[/]")


# ---------------- export / import ----------------

@app.command()
def export(
    file: Path = typer.Argument(Path("bookmarks.md"), help="输出的 Markdown 文件"),
    tag: Optional[str] = typer.Option(None, "-t", "--tag", help="只导出指定标签"),
    since: Optional[str] = typer.Option(None, "--since", help="起始日期，如 2026-07-01"),
    before: Optional[str] = typer.Option(None, "--before", help="截止日期，如 2026-07-24"),
    db: Optional[str] = DbOption,
):
    """导出书签为 Markdown（按标签分组）。"""
    _, _, _, _, export_svc = _services(db)
    try:
        count = export_svc.export_file(file, tag=tag, since=since, before=before)
    except ValueError as exc:
        console.print(f"[red]{exc}[/]")
        raise typer.Exit(code=1)
    console.print(f"[green]✓ 已导出 {count} 条书签[/] → {file}")


# ---------------- stats ----------------

@app.command()
def stats(db: Optional[str] = DbOption):
    """统计面板：总数、抓取状态、Top 标签、近 30 天新增趋势。"""
    conn = connect(resolve_db_path(db))
    stats_svc = StatsService(conn)

    overview = stats_svc.overview()
    status = overview["status"]
    console.print(f"\n[bold]书签总数：{overview['total']}[/]")
    console.print(
        f"  抓取成功 [green]{status.get('ok', 0)}[/] · "
        f"失败 [red]{status.get('failed', 0)}[/] · "
        f"未抓取 [yellow]{status.get('pending', 0)}[/]"
    )

    top = stats_svc.top_tags(10)
    if top:
        table = Table(title="Top 标签")
        table.add_column("标签", style="green")
        table.add_column("书签数", justify="right")
        max_cnt = top[0][1]
        for name, cnt in top:
            bar = "█" * max(1, round(cnt / max_cnt * 20))
            table.add_row(f"{name}  {bar}", str(cnt))
        console.print(table)

    daily = stats_svc.recent_daily(30)
    new_total = sum(c for _, c in daily)
    if new_total:
        console.print(f"[bold]近 30 天新增：{new_total} 条[/]（按 UTC 日期）")
        max_cnt = max(c for _, c in daily)
        for d, c in daily:
            if c == 0:
                continue
            bar = "█" * max(1, round(c / max_cnt * 30))
            console.print(f"  {d}  {bar} {c}")
    conn.close()


@app.command("import")
def import_cmd(
    file: Path = typer.Argument(..., help="浏览器导出的书签 HTML 文件"),
    no_fetch: bool = typer.Option(False, "--no-fetch", help="跳过抓取，仅导入 URL"),
    flat_tags: bool = typer.Option(
        False, "--flat-tags",
        help="嵌套文件夹只取最内层作标签（v1.0 行为）；默认拆分为多级标签",
    ),
    workers: int = typer.Option(8, "--workers", help="抓取并发线程数"),
    timeout: float = typer.Option(10.0, "--timeout", help="单个 URL 抓取超时秒数"),
    db: Optional[str] = DbOption,
):
    """从浏览器书签 HTML 文件批量导入（自动去重）。"""
    # 大批量导入前自动备份一次（防误操作，仅当库已有数据时）
    db_path = resolve_db_path(db)
    if db_path.exists() and db_path.stat().st_size > 0:
        backup_path = backup_service.backup(db_path)
        console.print(f"[dim]已自动备份当前库 → {backup_path}[/]")

    _, bm_svc, _, _, export_svc = _services(db)
    entries = export_svc.parse_browser_html(file, split_nested=not flat_tags)
    if not entries:
        console.print("[yellow]文件中没有找到书签[/]")
        raise typer.Exit(code=1)

    if no_fetch:
        # 不抓取时走单事务批量插入（比逐条提交快数十倍）
        payload = [
            {"url": url, "tags": folder_tags, "note": "", "title": title}
            for url, title, folder_tags in entries
        ]
        with console.status(f"批量导入 {len(payload)} 条书签...", spinner="dots"):
            added, skipped = bm_svc.bulk_add(payload, fetch_metadata=False)
        console.print(f"[green]✓ 导入完成：新增 {added} 条，去重跳过 {skipped} 条[/]")
        return

    # 抓取模式：线程池并发抓取 + 单事务入库
    payload = [
        {"url": url, "tags": folder_tags, "note": "", "title": title}
        for url, title, folder_tags in entries
    ]
    with console.status(f"并发抓取 {len(payload)} 条书签...", spinner="dots") as status:
        def _progress(done: int, total: int) -> None:
            status.update(f"抓取中… {done}/{total}")

        added, skipped, fetched_ok = bm_svc.bulk_import(
            payload, max_workers=workers, timeout=timeout, on_progress=_progress
        )
    console.print(
        f"[green]✓ 导入完成：新增 {added} 条，去重跳过 {skipped} 条，"
        f"抓取成功 {fetched_ok} 条（失败 {added - fetched_ok} 条可 bm refetch 重试）[/]"
    )


# ---------------- backup / restore ----------------

@app.command()
def backup(
    dir: Optional[Path] = typer.Argument(None, help="备份目录（默认 <db目录>/backups/）"),
    list_backups: bool = typer.Option(False, "--list", help="列出现有备份"),
    db: Optional[str] = DbOption,
):
    """备份数据库（gzip 压缩，保留最近 10 份）。"""
    db_path = resolve_db_path(db)
    if list_backups:
        files = backup_service.list_backups(db_path, backup_dir=dir)
        if not files:
            console.print("[yellow]还没有备份[/]")
            return
        for f in files:
            console.print(f"{f.name}  [dim]{f.stat().st_size / 1024:.1f} KB[/]")
        return
    try:
        dest = backup_service.backup(db_path, backup_dir=dir)
    except FileNotFoundError as exc:
        console.print(f"[red]{exc}[/]")
        raise typer.Exit(code=1)
    console.print(f"[green]✓ 备份完成[/] → {dest}（{dest.stat().st_size / 1024:.1f} KB）")


@app.command()
def restore(
    file: Path = typer.Argument(..., help="备份文件（.db.gz）"),
    yes: bool = typer.Option(False, "-y", "--yes", help="跳过确认"),
    db: Optional[str] = DbOption,
):
    """从备份恢复数据库（恢复前自动备份当前库）。"""
    db_path = resolve_db_path(db)
    if not file.exists():
        console.print(f"[red]备份文件不存在：{file}[/]")
        raise typer.Exit(code=1)
    if not yes:
        typer.confirm(f"确认用 {file.name} 覆盖当前数据库？", abort=True)
    safety = backup_service.restore(file, db_path)
    console.print(f"[green]✓ 已恢复[/] → {db_path}")
    if safety:
        console.print(f"[dim]恢复前的旧库已自动备份 → {safety}[/]")


# ---------------- 工具 ----------------

class _null_ctx:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


if __name__ == "__main__":
    app()
