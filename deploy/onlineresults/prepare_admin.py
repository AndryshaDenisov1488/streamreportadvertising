"""Generate patched catalog and vhost in the staging directory, never in place."""
from hashlib import sha256
from pathlib import Path


def source(path, *digests):
    data = Path(path).read_bytes()
    if sha256(data).hexdigest() not in digests:
        raise SystemExit(f"Review changed production source: {path}")
    return data.decode().replace('\r\n', '\n')


catalog = source('/var/www/html/index.php',
                 '697554709187ac39cff052a5f425f401d846a22a853efe6f1a864ba5af6182f0',
                 'bd39347a4d24b47949285f6050e0ba7dd1533341de968dfe50ae5c7f061b8732')
if '/.board-admin/boards.php' not in catalog:
    catalog = catalog.replace("'.cache',", "'.cache', '.board-admin',")
    catalog = catalog.replace("if (isset($_GET['serve_html'])",
                              "require __DIR__ . '/.board-admin/boards.php';\n\nif (isset($_GET['serve_html'])")
    catalog = catalog.replace('strpos($fullPath, $base) !== 0',
                              "!preg_match('/\\.html?$/iD', $fullPath) || isHidden($fullPath)")
catalog = catalog.replace("isHidden($fullPath)", "!str_starts_with($fullPath, $base . '/')")
catalog = catalog.replace(" && !isHidden($info['abs'])", "")
catalog = catalog.replace('$allEvents = collectEvents(__DIR__);', """$allEvents = array_values(array_filter(
        collectEvents(__DIR__),
        static fn(array $e): bool => !isHidden(__DIR__ . '/' . $e['path'])
    ));""")
Path('index.php').write_text(catalog.replace('public, max-age=60', 'no-store'))

site = source('/etc/nginx/sites-available/onlineresults.ru',
              'faf5ec3cdebf56dd627798d159e5058a952c22367d299939783a34241b5b73e2',
              '7bc103ae3c5ab252546aa3fd27caec6e54b4a733d4a437cf5a492161d488dfc7')
if 'location = /_board_visibility' in site:
    start = site.index('    location = /_board_visibility')
    end = site.index('    }', start) + len('    }')
    site = site[:start] + site[end:]
    site = site.replace('        set $board_file $request_filename;\n', '')
    site = site.replace('        auth_request /_board_visibility;\n', '')
    Path('site').write_text(site)
    raise SystemExit(0)
# Keep uploaded HTML on a separate origin from the authenticated UI.
site = """limit_req_zone $binary_remote_addr zone=board_login:1m rate=10r/m;
map "$host:$uri" $boards_public_redirect {
    default 0;
    ~^www\\.onlineresults\\.ru:/admin$ 0;
    ~^www\\.onlineresults\\.ru: 1;
}
""" + site.replace('    root /var/www/html;', """
    if ($boards_public_redirect) { return 302 https://onlineresults.ru$request_uri; }
    root /var/www/html;

    location = /admin/ { return 302 https://www.onlineresults.ru/admin; }
    location = /admin {
        if ($host != www.onlineresults.ru) { return 302 https://www.onlineresults.ru/admin; }
        limit_req zone=board_login burst=8 nodelay;
        limit_req_status 429;
        auth_basic "Online Results";
        auth_basic_user_file /var/www/html/.board-admin/users;
        include fastcgi_params;
        fastcgi_param SCRIPT_FILENAME $document_root/index.php;
        fastcgi_param BOARD_ADMIN 1;
        fastcgi_pass unix:/run/php/php8.5-fpm.sock;
    }""")
site = site.replace('expires 30d;', 'expires off;').replace('public, max-age=2592000', 'private, no-store')
Path('site').write_text(site)
