# The work in progress, next to `bzsh`: brew install --HEAD true-line/bzsh/bzsh-dev
class BzshDev < Formula
  desc "Port of zsh to the Blood language, work in progress"
  homepage "https://github.com/true-line/bzsh"
  license all_of: ["MIT-0", "MIT", "MIT-Modern-Variant"]
  # Set HOMEBREW_BZSH_DEV_BRANCH to build another branch.
  head "https://github.com/true-line/bzsh.git", branch: ENV.fetch("HOMEBREW_BZSH_DEV_BRANCH", "claude/next")

  depends_on arch: :arm64
  depends_on macos: :sequoia

  def install
    # Outside the build folder, where Blood refuses to put its cache.
    mktemp do
      # The branch can need a newer Blood than this formula knows, so its own script names the version
      # and the checksum.
      blood = Utils.safe_popen_read("sh", buildpath/"tests/fetch-blood.sh", Pathname.pwd/"blood").chomp
      ENV["BLOOD_CACHE_DIR"] = Pathname.pwd/"cache"
      cd(buildpath) { system "#{blood}/blood", "build", "bzsh", "--release", "-o", buildpath/"bzsh-program" }
    end
    # The program looks at its name: as `bzsh-dev` it would act as sh, so that is a script.
    libexec.install "bzsh-program" => "bzsh"
    (bin/"bzsh-dev").write <<~SH
      #!/bin/sh
      exec "#{opt_libexec}/bzsh" "$@"
    SH
    prefix.install Dir["LICENSE*"]
    prefix.install "posix/LICENSE" => "LICENSE-posix"
  end

  def caveats
    <<~EOS
      Start it with `bzsh-dev -l`. Don't make it your login shell: it can be broken.
      It reads the same startup files and writes the same history as your own shell;
      `bzsh-dev -f` starts without them.
      Update with: brew upgrade --fetch-HEAD bzsh-dev
    EOS
  end

  test do
    assert_equal "zsh b2a2", shell_output("#{bin}/bzsh-dev -fc 'a=(b.x a.x); print -n $(emulate) ${(oj:2:)a:r}2'")
  end
end
