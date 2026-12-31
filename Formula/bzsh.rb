# Builds from source, because there is no release yet: brew install --HEAD true-line/bzsh/bzsh
class Bzsh < Formula
  desc "Port of zsh to the Blood language"
  homepage "https://github.com/true-line/bzsh"
  license all_of: ["MIT-0", "MIT", "MIT-Modern-Variant"]
  # Set HOMEBREW_BZSH_BRANCH to build another branch.
  head "https://github.com/true-line/bzsh.git", branch: ENV.fetch("HOMEBREW_BZSH_BRANCH", "main")

  depends_on arch: :arm64
  depends_on macos: :sequoia

  # The version that workspace.blood pins. Only needed to build.
  resource "blood" do
    url "https://github.com/anomalyco/blood/releases/download/v0.0.28/blood-0.0.28-macos-arm64.tar.gz"
    sha256 "67037f4b13d6e8eacfd9f320dac2a02f9f6fe393263bed06d02ba281db2d9ee1"
  end

  def install
    # `brew upgrade` can build new source with a formula that is a day old.
    pinned = (buildpath/"workspace.blood").read[/toolchain: "([^"]+)"/, 1]
    if resource("blood").url.exclude?("/v#{pinned}/")
      odie "This formula is out of date. Run: brew update && brew upgrade --fetch-HEAD bzsh; brew link bzsh"
    end

    resource("blood").stage do
      blood = Pathname.pwd/"blood"
      # Homebrew's home is in the build folder, where Blood refuses to put its cache.
      ENV["BLOOD_CACHE_DIR"] = Pathname.pwd/"cache"
      cd(buildpath) { system blood, "build", "bzsh", "--release", "-o", buildpath/"bzsh-program" }
    end
    # HOMEBREW_BZSH_BRANCH can name a branch without the page.
    man1.install "docs/skills.1" if File.exist?("docs/skills.1")
    bin.install "bzsh-program" => "bzsh"
    prefix.install Dir["LICENSE*"]
    prefix.install "posix/LICENSE" => "LICENSE-posix"
  end

  def caveats
    <<~EOS
      To make bzsh your login shell:
        echo #{opt_bin}/bzsh | sudo tee -a /etc/shells
        chsh -s #{opt_bin}/bzsh
      Use that path. An upgrade removes #{HOMEBREW_PREFIX}/bin/bzsh while it builds,
      and any path with "Cellar" in it for good, and then new terminals can't start.
      Update with this, not with `brew reinstall`:
        brew update && brew upgrade --fetch-HEAD bzsh

      Before you uninstall bzsh, switch back:
        chsh -s /bin/zsh
    EOS
  end

  test do
    assert_equal "b2a2", shell_output("#{bin}/bzsh -fc 'a=(b.x a.x); print -n ${(oj:2:)a:r}2'")
  end
end
