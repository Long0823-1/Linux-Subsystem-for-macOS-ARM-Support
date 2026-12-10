extern void wpinject_start(void);
__attribute__((constructor)) static void wpinject_ctor(void) { wpinject_start(); }
