// Kept out of the .ino files on purpose: the Arduino builder adds its own
// C++ prototype for every .ino function, which clashes with this C hook.
#include "config.h"

#ifdef OTA_PUBLIC_KEY
// Tell the Arduino core not to auto-confirm a freshly installed build at
// boot. ota.ino confirms it once the server has answered, and rolls back
// otherwise.
extern "C" bool verifyRollbackLater() { return true; }
#endif
