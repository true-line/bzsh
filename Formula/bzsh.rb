# Builds from source, because there is no release yet: brew install --HEAD true-line/bzsh/bzsh
class Bzsh < Formula
  desc "Port of zsh to the Blood language"
  homepage "https://github.com/true-line/bzsh"
  license "MIT-Modern-Variant"
  # Set HOMEBREW_BZSH_BRANCH to build another branch.
  head "https://github.com/true-line/bzsh.git", branch: ENV.fetch("HOMEBREW_BZSH_BRANCH", "main")

  depends_on arch: :arm64
  depends_on macos: :sequoia

  # The version that workspace.blood pins. Only needed to build.
  resource "blood" do
    url "https://github.com/anomalyco/blood/releases/download/v0.0.27/blood-0.0.27-macos-arm64.tar.gz"
    sha256 "cc95dee3f8a31e936fe7514a99278d6b0498cbb72079a117b37cb08515e1ce2a"
  end

  def install
    resource("blood").stage do
      blood = Pathname.pwd/"blood"
      # Homebrew's home is in the build folder, where Blood refuses to put its cache.
      ENV["BLOOD_CACHE_DIR"] = Pathname.pwd/"cache"
      cd(buildpath) { system blood, "build", "bzsh", "--release", "-o", buildpath/"bzsh-program" }
    end
    bin.install "bzsh-program" => "bzsh"
    prefix.install "LICENSE-zsh"
  end

  def caveats
    <<~EOS
      To make bzsh your login shell:
        echo #{opt_bin}/bzsh | sudo tee -a /etc/shells
        chsh -s #{opt_bin}/bzsh
      Use that path, not one with "Cellar" in it: an upgrade removes those, and
      then new terminals can't start.

      Before you uninstall bzsh, switch back:
        chsh -s /bin/zsh
    EOS
  end

  test do
    assert_equal "b2a2", shell_output("#{bin}/bzsh -fc 'a=(b.x a.x); print -n ${(oj:2:)a:r}2'")
  end
end
