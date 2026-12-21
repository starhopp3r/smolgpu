# Trade host-side page history for small scanout storage

Flash pairs adjacent pixels, but each PSRAM pairs pixels eight positions apart so that the first half of a group can display while the second half accumulates in 32 bits. Whole-byte host writes avoid reading, merging and writing a partner pixel on a bus already serving scanout. No readback, copy on swap or automatic erase is provided.

## Consequences

- Logical colors `0…F` encode as `08 19 2A 3B 4C 5D 6E 7F` in RAM and `01 23 45 67 89 AB CD EF` in flash. Test both encoders with independent decoders. Flash `0F 81` yields `0,F,8,1`; slot 1, bank 1 and final payload end are `0x004000`, `0x400000` and `0xFFFBCF` respectively.
- RAM byte address is `128*sy + 8*g + k`, where `g=sx>>4` and `k=sx&7`. The high pixel is at `16*g+k`, the low at `16*g+k+8`. Byte 79 ends a row; a full fill skips padding, a patch must seek again or present. A trailing seek is incomplete. Allow backwards seeks and rewrites only between completed runs. Full transfers cannot seek.
- After priming B then A black, front A, send `92 C2 DD E1 F3 AF B0 91` for `F0` on B at `0x001693`: white (35,45), black (43,45), unchanged (36,45). Then `92 C7 D7 E4 FF A1 B2 91` puts `12` on A at `0x003BCF` for (151,119) and (159,119). `92 C2 DD E1 F3 A0 B0 91` erases B’s original white. Check padding, both independent images and explicit recovery after invalid `C7 D8` or `E5 F0`.
- The aligned 16×16 demo writes eight bytes per row. On rows 48…63 draw x=0 on B, 16 on A, then erase 0 on B before drawing 32 and erase 16 on A before drawing 48. Retain physical-page history across loop wrap. First two moves use 128 bytes each, next two 256 each. Time visible swaps over a sustained loop separately from the four-move fixture; sweep at least 12 initial raster phases.
- No partial presentation: protect the original chip, cursor and byte until retirement. Premature PRESENT, busy writes, malformed fields and overflow must not corrupt the front. Finish an active transaction except on reset; abandoned or faulty back pages need full replacement. Test held requests, overlaps and both swap directions.
