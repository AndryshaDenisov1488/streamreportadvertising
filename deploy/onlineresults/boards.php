<?php
declare(strict_types=1);

const STATE = __DIR__ . '/hidden';

function marker(string $directory): string
{
    return STATE . '/' . hash('sha256', $directory);
}

function isHidden(string $path): bool
{
    $root = dirname(__DIR__);
    $dir = realpath($path);
    if (!$dir || !str_starts_with($dir, $root . '/')) {
        return true;
    }
    while ($dir !== $root) {
        if (is_file(marker($dir))) {
            return true;
        }
        $dir = dirname($dir);
    }
    return false;
}

if (!is_readable(STATE)) {
    http_response_code(503);
    exit;
}

if (isset($_SERVER['BOARD_FILE'])) {
    $file = $_SERVER['BOARD_FILE'];
    http_response_code(realpath($file) !== dirname(__DIR__) && file_exists($file) && isHidden($file) ? 403 : 204);
    exit;
}

if (($_SERVER['BOARD_ADMIN'] ?? '') !== '1') {
    return;
}

header('Cache-Control: no-store');
header('Referrer-Policy: no-referrer');
header('Content-Type: text/html; charset=UTF-8');
session_name('__Host-boards');
session_start(['cookie_secure' => true, 'cookie_httponly' => true, 'cookie_samesite' => 'Strict',
               'cookie_path' => '/', 'use_strict_mode' => true]);
$csrf = $_SESSION['csrf'] ??= bin2hex(random_bytes(24));
header("Content-Security-Policy: default-src 'none'; script-src 'nonce-$csrf'; style-src 'unsafe-inline'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'");
$notice = $_SESSION['notice'] ?? '';
unset($_SESSION['notice']);
$events = collectEvents(dirname(__DIR__));
if ($_SERVER['REQUEST_METHOD'] === 'POST') {
    if (!is_string($_POST['csrf'] ?? null) || !hash_equals($csrf, $_POST['csrf'])) {
        http_response_code(403);
        exit('Обновите страницу и повторите действие.');
    }
    $path = $_POST['path'] ?? null;
    $action = $_POST['action'] ?? null;
    if (!in_array($path, array_column($events, 'path'), true) || !in_array($action, ['hide', 'show'], true)) {
        http_response_code(400);
        exit('Табло не найдено. Обновите страницу.');
    }
    $dir = realpath(dirname(__DIR__) . '/' . $path);
    if (!$dir || !str_starts_with($dir, dirname(__DIR__) . '/')) {
        http_response_code(409);
        exit('Папка недоступна.');
    }
    $flag = marker($dir);
    $ok = $action === 'hide' ? touch($flag) : (!is_file($flag) || unlink($flag));
    if (!$ok) {
        http_response_code(500);
        exit('Не удалось сохранить изменение. Попробуйте ещё раз.');
    }
    $_SESSION['notice'] = ($action === 'hide' ? 'Скрыто — ' : 'Опубликовано — ') . $path;
    header('Location: /admin', true, 303);
    exit;
}
foreach ($events as &$event) {
    $event['hidden'] = isHidden(dirname(__DIR__) . '/' . $event['path']);
}
unset($event);
require __DIR__ . '/admin-view.php';
exit;
