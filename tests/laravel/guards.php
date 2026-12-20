<?php
declare(strict_types=1);

use Illuminate\Http\Request;
use Illuminate\Support\Facades\Auth;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Gate;
use Illuminate\Support\Facades\Route;
use Illuminate\Support\Facades\Schema;
use Illuminate\Session\Middleware\StartSession;
use LaraBind\Laravel\Native;

$app = require __DIR__.'/app.php';
config([
    'database.default' => 'auth_fixture',
    'database.connections.auth_fixture' => ['driver'=>'sqlite', 'database'=>':memory:'],
    'auth.providers.members' => ['driver'=>'database', 'table'=>'members'],
    'auth.guards.browser' => ['driver'=>'session', 'provider'=>'members'],
    'auth.guards.api' => ['driver'=>'token', 'provider'=>'members', 'hash'=>true],
]);
Schema::create('members', static function ($table) {
    $table->integer('id')->primary();
    $table->string('api_token')->unique();
    $table->string('password');
});
$tokens = [];
foreach ([7,8] as $id) {
    $tokens[$id] = bin2hex(random_bytes(24));
    DB::table('members')->insert(['id'=>$id, 'api_token'=>hash('sha256', $tokens[$id]), 'password'=>'']);
}
$protected = static function (Request $request, Native $native) {
    $member = $request->user();
    if (!Gate::forUser($member)->allows('access-native')) {
        return response('Denied', 403);
    }
    return response($native->scope(fn ($api) =>
        $api->go_larabind_local_application_app_Greeting($api->rust_app_normalize('member'))));
};
Route::get('/token', $protected)->middleware('auth:api');
Route::middleware(StartSession::class)->group(static function () use ($protected) {
    // This endpoint exists only inside the isolated CLI test kernel.
    Route::post('/fixture-login', static function () {
        Auth::guard('browser')->loginUsingId(7);
        return response('ok');
    });
    Route::get('/session', $protected)->middleware('auth:browser');
});
$kernel = $app->make(Illuminate\Contracts\Http\Kernel::class);
$send = static function (string $path, ?string $token = null, array $cookies = []) use ($kernel, $app) {
    Auth::forgetGuards();
    $app->make('session')->forgetDrivers();
    $app->forgetInstance('session.store');
    $app->forgetScopedInstances();
    $headers = ['HTTP_ACCEPT'=>'application/json'];
    if ($token !== null) {
        $headers['HTTP_AUTHORIZATION'] = 'Bearer '.$token;
    }
    $request = Request::create($path, $path === '/fixture-login' ? 'POST' : 'GET', [], $cookies, [], $headers);
    $response = $kernel->handle($request);
    $kernel->terminate($request, $response);
    return $response;
};
$cookies = [];
foreach ($send('/fixture-login')->headers->getCookies() as $cookie) {
    $cookies[$cookie->getName()] = $cookie->getValue();
}
for ($iteration = 0; $iteration < 20; ++$iteration) {
    check($send('/session', null, $cookies)->getContent() === 'Hello MEMBER', 'session guard');
    check($send('/token', null, $cookies)->getStatusCode() === 401, 'session cannot authorize API');
    check($send('/token', $tokens[7])->getContent() === 'Hello MEMBER', 'API guard');
    check($send('/session', $tokens[7])->getStatusCode() === 401, 'API cannot authorize session');
    check($send('/token', $tokens[8])->getStatusCode() === 403, 'native policy denial');
    check($send('/token', 'invalid')->getStatusCode() === 401, 'invalid credential');
}
echo "Laravel guards passed\n";
