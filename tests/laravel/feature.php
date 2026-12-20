<?php
declare(strict_types=1);

use Illuminate\Http\Request;
use LaraBind\Laravel\Native;

$app = require __DIR__.'/app.php';
$kernel = $app->make(Illuminate\Contracts\Http\Kernel::class);
if (PHP_SAPI !== 'cli') {
    $request = Request::capture();
    $response = $kernel->handle($request);
    if (PHP_SAPI === 'fpm-fcgi') {
        $response->headers->set('X-Fixture-Pid', (string) getmypid());
    }
    $response->send();
    $kernel->terminate($request, $response);
    return;
}
$send = static function (int $id, array $cookies = []) use ($kernel) {
    app("session")->forgetDrivers();
    app()->forgetInstance("session.store");
    $request = Request::create('/greet', 'GET', [], $cookies, [], [
        'HTTP_X_FIXTURE_USER' => (string)$id, 'HTTP_X_INERTIA' => 'true',
    ]);
    $response = $kernel->handle($request);
    $kernel->terminate($request, $response);
    return $response;
};
check($send(8)->getStatusCode() === 403, 'permission denied before controller');
$first = $send(7);
check($first->headers->get('X-Authorized') === 'yes', 'middleware response');
check($first->getData(true)['props']['message'] === 'Hello LARABIND', 'native greeting');
$cookies = [];
foreach ($first->headers->getCookies() as $cookie) {
    $cookies[$cookie->getName()] = $cookie->getValue();
}
check(isset($cookies['seen']), 'cookie');
check($send(7, $cookies)->getData(true)['props']['visits'] === 2, 'session continuity');
check($send(7)->getData(true)['props']['visits'] === 1, 'session isolation');
for ($iteration = 0; $iteration < 100; ++$iteration) {
    check($send(7)->getData(true)['props']['visits'] === 1, 'fresh request scope');
}
// Laravel testing may consume the response after kernel termination.
$upload = Illuminate\Http\UploadedFile::fake()->createWithContent('input.bin', "test\0data");
$request = Request::create('/upload', 'POST', [], [], ['file' => $upload], ['HTTP_X_FIXTURE_USER' => '7']);
$response = $kernel->handle($request);
$kernel->terminate($request, $response);
ob_start();
$response->sendContent();
$body = ob_get_clean();
check($body === "test\0data", 'late streamed service invocation');
$app->instance(Native::class, new class implements Native {
    public function scope(Closure $operation): mixed { return $operation($this); }
    public function rust_app_allowed(int $id): bool { return true; }
    public function rust_app_normalize(string $name): string { return 'fake'; }
    public function go_larabind_local_application_app_Greeting(string $name): string { return $name; }
});
check($send(8)->getData(true)['props']['message'] === 'fake', 'service substitution');
echo "Laravel feature passed\n";
