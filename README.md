# YTFLAC V2.0

![YTFLAC V2.0](thumbnail.png)

YTFLAC downloads audio from YouTube and YouTube Music, converts it to FLAC, and adds available artwork and metadata. It can also add lyrics when available. The command-line tool runs on Windows, macOS, Linux, and Termux.

## Install

### Windows (PowerShell)

```powershell
irm https://raw.githubusercontent.com/xauusd25/YTFLAC/main/install.ps1 | iex
```

### macOS and Linux

```bash
curl -fsSL https://raw.githubusercontent.com/xauusd25/YTFLAC/main/install.sh | bash
```

### Termux

```bash
pkg update
pkg install curl
curl -fsSL https://raw.githubusercontent.com/xauusd25/YTFLAC/main/install.sh | bash
```

## Commands

```text
ytf                         Start the interactive downloader
ytf -o <folder>             Choose a download folder
ytf --check                 Check required dependencies
ytf -V, --version           Show the version
ytf -h, --help              Show all commands
ytf -U, --update            Update YTFLAC
ytf -rm, --remove           Uninstall YTFLAC
```

`ytf -U` and `ytf --update` detect Windows, macOS, Linux, or Termux and run the matching installer directly. They skip the installer’s action menu. `ytf -rm` and `ytf --remove` uninstall the tool.

`ytflac` is also available as a command name.

## Audio files

Downloads are saved to `~/Downloads/YTFLAC` by default. Use `-o` to choose another folder. YTFLAC embeds available cover art and metadata, and adds lyrics when available. FLAC conversion does not restore audio detail that was absent from the source stream.

## Requirements

The installer provides Python and the required packages. FFmpeg is used for FLAC conversion and artwork processing. Run `ytf --check` to review the setup.

## Responsible use

Download only content you have the right to save, and follow copyright law and YouTube’s terms.

## License

MIT. See [LICENSE](LICENSE).


## Images

- `thumbnail.png` — README project thumbnail
- `social-preview.png` — upload this under GitHub repository Settings → General → Social preview
