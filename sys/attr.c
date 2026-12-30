/* C half of `attr.blood`: extended attributes of files, for zsh/attr. With `self` set, a symbolic link
 * stands for itself. */
#include <stdint.h>
#include <sys/types.h>
#include <sys/xattr.h>

#ifdef __APPLE__
#define HOW(self) (self) ? XATTR_NOFOLLOW : 0
#define GET(p, a, v, n, self) getxattr(p, a, v, n, 0, HOW(self))
#define LIST(p, v, n, self) listxattr(p, v, n, HOW(self))
#define SET(p, a, v, n, self) setxattr(p, a, v, n, 0, HOW(self))
#define DROP(p, a, self) removexattr(p, a, HOW(self))
#else
#define GET(p, a, v, n, self) ((self) ? lgetxattr(p, a, v, n) : getxattr(p, a, v, n))
#define LIST(p, v, n, self) ((self) ? llistxattr(p, v, n) : listxattr(p, v, n))
#define SET(p, a, v, n, self) ((self) ? lsetxattr(p, a, v, n, 0) : setxattr(p, a, v, n, 0))
#define DROP(p, a, self) ((self) ? lremovexattr(p, a) : removexattr(p, a))
#endif

/* With no room, these two give the size that is needed. */
int64_t bzsys_attr_get(const char *path, const char *name, int self, uint8_t *out, size_t n) {
    return GET(path, name, n ? (void *)out : 0, n, self);
}

int64_t bzsys_attr_list(const char *path, int self, uint8_t *out, size_t n) {
    return LIST(path, n ? (char *)out : 0, n, self);
}

int bzsys_attr_set(const char *path, const char *name, int self, const uint8_t *value, size_t n) {
    return SET(path, name, value, n, self);
}

int bzsys_attr_drop(const char *path, const char *name, int self) { return DROP(path, name, self); }
