<?php
declare(strict_types=1);

use Illuminate\Foundation\Application;
use Illuminate\Http\Request;
use Illuminate\Auth\GenericUser;
use Illuminate\Session\Middleware\StartSession;
use Illuminate\Support\Facades\Gate;
use Illuminate\Support\Facades\Route;
use Inertia\Inertia;
use LaraBind\Laravel\Native;
use Rust\Services\AppService as RustApp;
use Go\Services\AppService as GoApp;
use LaraBind\Laravel\LaraBindServiceProvider;
use LaraBind\Laravel\Transfer;
use LaraBind\VerifiedBackend;

require __DIR__.'/vendor/autoload.php';

function check(bool $condition, string $label): void
{
    if (!$condition) {
        throw new RuntimeException($label);
    }
}

final class AuthorizeFeature
{
    public function handle(Request $request, Closure $next)
    {
        $user = new GenericUser(['id' => (int)$request->header('X-Fixture-User')]);
        $request->setUserResolver(fn () => $user);
        if (!Gate::forUser($user)->allows('access-native')) {
            return response('Denied', 403);
        }
        $request->attributes->set('authorized', true);
        $response = $next($request);
        $response->headers->set('X-Authorized', 'yes');
        return $response;
    }
}

final class GreetingController
{
    public function __invoke(Request $request)
    {
        check($request->attributes->get('authorized') === true, 'middleware order');
        $visits = $request->session()->increment('visits');
        $name = config('app.name');
        $message = GoApp::greeting(RustApp::normalize($name));
        return Inertia::render('Greeting', compact('message', 'visits'))->toResponse($request)
            ->withCookie(cookie('seen', 'yes'));
    }
}

$repo = dirname(__DIR__, 2);
$base = "$repo/target/laravel/framework";
foreach (['bootstrap/cache', 'storage/framework/sessions', 'storage/logs', 'config'] as $dir) {
    if (!is_dir("$base/$dir")) {
        mkdir("$base/$dir", 0700, true);
    }
}
$app = Application::configure(basePath: $base)->withMiddleware()->withExceptions()->create();
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();
$app->register(\Inertia\ServiceProvider::class);
$directory = "$repo/target/laravel/application";
$pointer = json_decode(file_get_contents("$directory/current.json"), true, flags: JSON_THROW_ON_ERROR);
config(['app.name' => ' larabind ', 'app.key' => 'base64:'.base64_encode(random_bytes(32)),
    'session.driver' => 'file', 'cache.default' => 'array', 'session.lottery' => [0,100],
    'larabind.bundle' => "$directory/".$pointer['build'], 'larabind.sha256' => $pointer['bundle_sha256']]);
$app->bind(VerifiedBackend::class, static function () use ($repo) {
    if (extension_loaded('larabind')) {
        return new LaraBind\ExtensionBackend();
    }
    if (class_exists(LaraBind\PreloadedHost::class, false)) {
        return LaraBind\FfiBackend::preloaded();
    }
    $suffix = PHP_OS_FAMILY === 'Darwin' ? 'dylib' : 'so';
    return LaraBind\FfiBackend::open("$repo/target/interop/host.$suffix", file_get_contents("$repo/target/interop/host.ffi.h"));
});
$app->register(LaraBindServiceProvider::class);
Gate::define('access-native', fn ($user) => RustApp::allowed($user->id));
Route::middleware([StartSession::class, AuthorizeFeature::class])->group(function () {
    Route::get('/greet', GreetingController::class);
    Route::post('/upload', fn (Request $request, Transfer $transfer) =>
        $transfer->stream($request->file('file'), 1048576,
            fn ($block) => GoApp::block(RustApp::block($block))));
});
return $app;
