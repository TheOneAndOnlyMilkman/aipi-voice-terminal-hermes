// SPDX-License-Identifier: Apache-2.0
// Optional installed-wheel asset directory; no machine-specific browser path.
import {pathToFileURL} from 'node:url';
import {resolve} from 'node:path';
export const staticURL=process.env.AIPI_STATIC_DIR
  ? pathToFileURL(resolve(process.env.AIPI_STATIC_DIR)+'/')
  : new URL('../src/aipi_voice_terminal/static/',import.meta.url);
