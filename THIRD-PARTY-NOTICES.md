# Third party notices

cinder-ui itself is GPL-3.0, see [LICENSE](LICENSE). This is what's in the repo that somebody else wrote.

## Discord Embedded App SDK

https://github.com/discord/embedded-app-sdk, version 2.5.0, MIT.

`ui/vendor/discord-sdk.js` is Discord's SDK bundled into one file with esbuild and nothing else changed. `scripts/build_discord_sdk.sh` makes the same file again.

```
MIT License

Copyright (c) 2024 Discord Inc.

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the “Software”), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED “AS IS”, WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
```

Everything in the requirements files gets installed from PyPI and isn't in this repo. Those packages and the models have their own licenses. The models are listed in [LICENSES.md in cinder](https://github.com/cinderai/cinder/blob/main/docs/LICENSES.md).
