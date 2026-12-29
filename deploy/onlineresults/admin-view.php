<?php
$escape = static fn($value): string => htmlspecialchars((string) $value, ENT_QUOTES | ENT_SUBSTITUTE, 'UTF-8');
$seasons = array_unique(array_column($events, 'season'));
rsort($seasons);
$hiddenCount = count(array_filter($events, static fn($event) => $event['hidden']));
?>
<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Управление табло · OnlineResults</title>
<style>
* { box-sizing:border-box }
body { margin:0; color:#152e38; background:#f4f7f8; font:16px/1.5 system-ui,sans-serif }
main,header { max-width:1100px; margin:auto; padding:24px clamp(16px,4vw,48px) }
header,article,.filters { display:flex; align-items:center; gap:16px; justify-content:space-between }
header { border-bottom:1px solid #d6e1e4 }
header strong { font-size:20px; letter-spacing:-.7px }
a { color:#00694f; text-underline-offset:4px }
h1,h2,p { margin:0; overflow-wrap:anywhere }
h1 { font-size:clamp(28px,4vw,38px); letter-spacing:-1px }
h2 { font-size:17px }
p,small { color:#506574 }
.notice { margin-top:16px; border-left:4px solid #126b59; padding:12px; background:white }
.filters { margin:24px 0 12px; gap:10px; flex-wrap:wrap }
input,select,button { min-height:44px; padding:9px 14px; border:1px solid #b1c3c9; border-radius:10px;
    color:inherit; font:inherit; background:white; min-width:0 }
input { flex:1 1 270px }
select { flex:1 1 150px }
button { cursor:pointer; font-weight:600; color:#254452; min-width:116px }
button:hover { background:#edf3f5 }
:focus-visible { outline:3px solid #0973bd; outline-offset:3px }
section { margin-top:10px; background:white; border-radius:16px; box-shadow:0 2px 9px #1634530b }
article { padding:18px 22px; border-bottom:1px solid #e3eaed }
article:last-child { border-bottom:none }
article div { flex:1; min-width:0 }
article p { margin:4px 0; font-size:14px }
small { display:block; overflow-wrap:anywhere }
.badge { font-size:14px; color:#006449; background:#e4f6ed; border-radius:20px; padding:4px 12px }
[data-status="hidden"] .badge { color:#814005; background:#fff1db }
[data-status="hidden"] button { background:#00694f; color:white; border-color:transparent }
[data-status="hidden"] button:hover { background:#004735 }
#empty { padding:30px 0; text-align:center }
[hidden] { display:none }
@media(max-width:680px) {
    article { flex-wrap:wrap; padding:16px }
    article div { flex-basis:100% }
    header { font-size:14px; flex-wrap:wrap }
}
</style>
</head>
<body>
<header><strong>OnlineResults</strong><a href="/">К каталогу ↗</a></header>
<main>
<h1>Управление табло</h1>
<p>Скрытое табло исчезает только из каталога. По прямой ссылке табло и его файлы по-прежнему доступны всем.</p>
<?php if ($notice !== ''): ?>
<p class="notice" role="status"><?= $escape($notice) ?></p>
<?php endif ?>
<div class="filters" hidden>
    <input id="query" type="search" aria-label="Поиск по названию, месту или папке" placeholder="Название, место или папка">
    <select id="season" aria-label="Сезон">
        <option value="">Все сезоны</option>
        <?php foreach ($seasons as $seasonLabel): ?>
        <option value="<?= $escape($seasonLabel) ?>"><?= $escape($seasonLabel) ?></option>
        <?php endforeach ?>
    </select>
    <select id="visibility" aria-label="Видимость">
        <option value="">Все табло (<?= count($events) ?>)</option>
        <option value="public">В каталоге (<?= count($events) - $hiddenCount ?>)</option>
        <option value="hidden">Скрытые (<?= $hiddenCount ?>)</option>
    </select>
</div>
<small id="count" aria-live="polite"></small>
<section aria-label="Табло">
<?php foreach ($events as $event): ?>
<article data-season="<?= $escape($event['season']) ?>" data-status="<?= $event['hidden'] ? 'hidden' : 'public' ?>">
    <div>
        <h2><?= $escape($event['title']) ?></h2>
        <p><?= $escape($event['dateLabel']) ?><?= empty($event['place']) ? '' : ' · ' . $escape($event['place']) ?></p>
        <small><?= $escape($event['path']) ?></small>
    </div>
    <span class="badge"><?= $event['hidden'] ? 'Скрыто' : 'В каталоге' ?></span>
    <form method="post" action="/admin">
        <input type="hidden" name="csrf" value="<?= $escape($csrf) ?>">
        <input type="hidden" name="path" value="<?= $escape($event['path']) ?>">
        <button type="submit" name="action" value="<?= $event['hidden'] ? 'show' : 'hide' ?>"
            aria-label="<?= $event['hidden'] ? 'Вернуть' : 'Скрыть' ?> табло «<?= $escape($event['title']) ?>»"><?= $event['hidden'] ? 'Вернуть' : 'Скрыть' ?></button>
    </form>
</article>
<?php endforeach ?>
</section>
<p id="empty" <?= $events ? 'hidden' : '' ?>><?= $events ? 'Совпадений нет. Измените запрос или фильтры.' : 'Пока нет табло.' ?></p>
</main>
<script nonce="<?= $escape($csrf) ?>">
const filters = document.querySelector('.filters');
const [query, season, visibility] = filters.querySelectorAll('input, select');
const rows = Array.from(document.querySelectorAll('article'), element => ({
    element, text: element.querySelector('div').textContent.toLowerCase()
}));
function applyFilters() {
    const search = query.value.trim().toLowerCase();
    let count = 0;
    for (const {element, text} of rows) {
        element.hidden = !text.includes(search)
            || (season.value !== '' && season.value !== element.dataset.season)
            || (visibility.value !== '' && visibility.value !== element.dataset.status);
        if (!element.hidden) count++;
    }
    document.getElementById('count').textContent = 'Показано ' + count + ' из ' + rows.length;
    document.getElementById('empty').hidden = count > 0;
}
filters.hidden = false;
filters.addEventListener('input', applyFilters);
document.addEventListener('submit', event => {
    const title = event.target.closest('article').querySelector('h2').textContent;
    const message = event.target.querySelector('button').value === 'hide'
        ? 'Скрыть табло «' + title + '» из каталога? Прямая ссылка останется доступна всем.'
        : 'Вернуть табло «' + title + '» в каталог?';
    if (!confirm(message)) {
        event.preventDefault();
        return;
    }
    try {
        sessionStorage.setItem('adminFilters', JSON.stringify([query.value, season.value, visibility.value, scrollY]));
    } catch {}
});
let previousY = 0;
try {
    const saved = sessionStorage.getItem('adminFilters');
    sessionStorage.removeItem('adminFilters');
    if (saved) [query.value, season.value, visibility.value, previousY] = JSON.parse(saved);
} catch {}
applyFilters();
if (previousY) window.scrollTo(0, previousY);
</script>
</body>
</html>
