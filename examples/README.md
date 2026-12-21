# 예시

Linux kernel의 XFS patch 둘을 이 skill로 만든 page입니다.

| file | 무엇 |
|---|---|
| `fsync-flush-seq-v4.html` | 완성된 page. 내려받아 browser로 엽니다 |
| `fsync-flush-seq-v4.notes.json` | 그 page의 글. Claude가 쓰는 file은 이것뿐입니다 |
| `first-screen.png`, `code.png` | 저장소 README에 쓴 screenshot |

## 출처

patch는 linux-xfs mailing list에 공개된 series "xfs: skip redundant fsync cache flushes" v4입니다: https://lore.kernel.org/r/20261221-xfs-fsync-flush-seq-v4-0-15a31f3d54ba@samsung.com

## 원래 patch와 다른 점

page는 kernel 저장소가 아니라 예시용으로 만든 작은 git 저장소에서 뽑았습니다.

- **code**: xfs-linux for-next `22d6f14a698a`의 `fs/xfs`만 넣고 patch 둘을 그대로 적용했습니다. 그래서 page의 commit SHA는 kernel 저장소에 없습니다.
- **commit message**: 본문만 두고 `Signed-off-by:` 같은 trailer는 뺐습니다.
- **경로**: page 끝의 `/dev/shm/diff-review-example`은 그 임시 저장소가 있던 곳이고 지금은 없습니다. 그래서 `dr_check.py`와 `dr_pagecheck.py`를 이 예시에 그대로 다시 돌릴 수는 없습니다.
- **반박 agent**: 예시라서 돌리지 않았습니다. page 끝에도 그렇게 적혀 있습니다.

## License

page와 그림에 들어 있는 Linux kernel code와 patch의 commit message는 GPL-2.0(`SPDX-License-Identifier: GPL-2.0`)을 따릅니다. 저장소의 MIT license는 이 발췌에 적용되지 않습니다.
