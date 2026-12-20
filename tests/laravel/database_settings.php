<?php
declare(strict_types=1);

function fixtureConnection(?string $sqlite = null): array
{
    $socket = getenv('LARABIND_FIXTURE_SOCKET');
    if (!$socket) {
        return ['driver' => 'sqlite', 'database' => $sqlite ?? ':memory:', 'prefix' => ''];
    }
    return match (getenv('LARABIND_FIXTURE_DRIVER')) {
        'pgsql' => ['driver' => 'pgsql', 'host' => $socket, 'port' => 5432,
            'database' => 'postgres', 'username' => 'fixture'],
        'mariadb' => ['driver' => 'mysql', 'unix_socket' => $socket,
            'database' => 'larabind_fixture', 'username' => 'root'],
        default => throw new LogicException('Unknown test database driver.'),
    };
}
