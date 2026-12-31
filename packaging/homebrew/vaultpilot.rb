cask "vaultpilot" do
  version "0.4.0"
  sha256 "REPLACE_WITH_RELEASE_SHA256"

  url "https://github.com/DontKwo/vaultpilot/releases/download/v#{version}/VaultPilot-macOS.dmg" # noqa: 26
  name "VaultPilot"
  desc "Local AI enrichment and read-only Immich organizer for photo and video archives"
  homepage "https://github.com/DontKwo/vaultpilot" # noqa: 26

  app "VaultPilot.app"
end
