// Run real PostgreSQL tests without starting Docker or a persistent system service.
package main

import (
	"crypto/rand"
	"encoding/hex"
	"fmt"
	"io"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"time"

	embeddedpostgres "github.com/fergusstrange/embedded-postgres"
)

func run() error {
	root, err := filepath.Abs(filepath.Join("..", ".."))
	if err != nil {
		return err
	}
	work, err := os.MkdirTemp("", "bizdar-postgres-test-")
	if err != nil {
		return err
	}
	defer os.RemoveAll(work)
	listener, err := net.Listen("tcp4", "127.0.0.1:0")
	if err != nil {
		return err
	}
	port := listener.Addr().(*net.TCPAddr).Port
	listener.Close()
	secret := make([]byte, 24)
	if _, err := rand.Read(secret); err != nil {
		return err
	}
	password := hex.EncodeToString(secret)
	config := embeddedpostgres.DefaultConfig().
		Version(embeddedpostgres.PostgresVersion("18.3.0")).Port(uint32(port)).
		Username("bizdar_test").Password(password).Database("bizdar_test").
		CachePath(filepath.Join(root, ".cache", "postgres-downloads")).
		RuntimePath(filepath.Join(work, "runtime")).DataPath(filepath.Join(work, "data")).
		StartTimeout(45 * time.Second).Logger(io.Discard).
		StartParameters(map[string]string{"listen_addresses": "127.0.0.1", "max_connections": "30"})
	database := embeddedpostgres.NewDatabase(config)
	if err := database.Start(); err != nil {
		return fmt.Errorf("start disposable PostgreSQL: %w", err)
	}
	defer database.Stop()
	peerDSN := ""
	if os.Getenv("BIZDAR_TEST_RECOVERY_PEER") == "1" {
		peerListener, err := net.Listen("tcp4", "127.0.0.1:0")
		if err != nil {
			return err
		}
		peerPort := peerListener.Addr().(*net.TCPAddr).Port
		peerListener.Close()
		peerConfig := config.Port(uint32(peerPort)).
			RuntimePath(filepath.Join(work, "peer-runtime")).DataPath(filepath.Join(work, "peer-data"))
		peer := embeddedpostgres.NewDatabase(peerConfig)
		if err := peer.Start(); err != nil {
			return fmt.Errorf("start disposable recovery peer: %w", err)
		}
		defer peer.Stop()
		peerDSN = fmt.Sprintf("postgresql://bizdar_test:%s@127.0.0.1:%d/bizdar_test", password, peerPort)
		fmt.Println("Recovery peer: independent PostgreSQL cluster on fresh private storage")
	}
	fmt.Println("Running integration tests on disposable PostgreSQL 18.3 (loopback only)")
	command := exec.Command("uv", "run", "--extra", "intelligence", "--extra", "workbench", "--extra", "recovery", "pytest", "tests/integration", "-q")
	command.Dir = root
	command.Stdout, command.Stderr = os.Stdout, os.Stderr
	command.Env = append(os.Environ(), fmt.Sprintf(
		"BIZDAR_TEST_DSN=postgresql://bizdar_test:%s@127.0.0.1:%d/bizdar_test", password, port))
	if peerDSN != "" {
		command.Env = append(command.Env, "BIZDAR_RESTORE_TEST_DSN="+peerDSN)
	}
	return command.Run()
}

func main() {
	if err := run(); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
