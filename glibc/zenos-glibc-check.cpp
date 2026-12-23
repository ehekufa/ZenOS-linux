// Проверяет, что программы, собранные под glibc и libstdc++, работают в ZenOS.
// Код возврата 0 — всё в порядке, 1 — хотя бы одна проверка не прошла.
#include <clocale>
#include <cstdio>
#include <cstring>
#include <ctime>
#include <cwctype>
#include <dlfcn.h>
#include <gnu/libc-version.h>
#include <iconv.h>
#include <pwd.h>
#include <stdexcept>
#include <string>
#include <thread>
#include <vector>

namespace {

int failures = 0;

void check(const char *name, bool ok)
{
	std::printf("  %-28s %s\n", name, ok ? "ok" : "FAILED");
	failures += !ok;
}

bool exceptions_work()
{
	try {
		(void)std::string("zen").at(42);
	} catch (const std::out_of_range &) {
		return true;
	}
	return false;
}

bool threads_work()
{
	std::vector<int> results(8);
	std::vector<std::thread> threads;
	for (int i = 0; i < 8; i++)
		threads.emplace_back([&results, i] { results[i] = i + 1; });
	for (auto &t : threads)
		t.join();
	int sum = 0;
	for (int r : results)
		sum += r;
	return sum == 36;
}

bool dlopen_works()
{
	void *lib = dlopen("libm.so.6", RTLD_NOW);
	if (!lib)
		return false;
	auto cosine = reinterpret_cast<double (*)(double)>(dlsym(lib, "cos"));
	bool ok = cosine && cosine(0.0) == 1.0;
	dlclose(lib);
	return ok;
}

bool russian_locale_works()
{
	if (!std::setlocale(LC_ALL, "ru_RU.UTF-8"))
		return false;
	std::tm january{};
	january.tm_mday = 1;
	char month[32];
	std::strftime(month, sizeof month, "%B", &january);
	return std::towupper(L'ж') == L'Ж' && std::strcmp(month, "января") == 0;
}

bool iconv_works()
{
	iconv_t cd = iconv_open("KOI8-R", "UTF-8");
	if (cd == reinterpret_cast<iconv_t>(-1))
		return false;
	char in[] = "Да", out[8] = {};
	char *src = in, *dst = out;
	size_t left = std::strlen(in), room = sizeof out;
	bool ok = iconv(cd, &src, &left, &dst, &room) == 0 && std::strcmp(out, "\xe4\xc1") == 0;
	iconv_close(cd);
	return ok;
}

bool nss_works()
{
	const passwd *root = getpwuid(0);
	return root && std::strcmp(root->pw_name, "root") == 0;
}

} // namespace

int main()
{
	std::printf("glibc %s\n", gnu_get_libc_version());
	check("C++ exceptions", exceptions_work());
	check("threads", threads_work());
	check("dlopen", dlopen_works());
	check("ru_RU.UTF-8 locale", russian_locale_works());
	check("iconv", iconv_works());
	check("NSS (/etc/passwd)", nss_works());
	return failures ? 1 : 0;
}
