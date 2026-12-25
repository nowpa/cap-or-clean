#!/usr/bin/env python3
"""CapOrClean — checks the checks.

Catches coding agents (and humans) making CI green by weakening the
checks instead of fixing the code: skipped tests, weakened assertions,
deleted test files, non-blocking CI steps, lowered coverage bars.

Zero dependencies, zero network calls, zero API keys. Deterministic rules
only — every finding points at an exact diff line.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import difflib
import json
import os
import re
import stat
import subprocess
import sys
from dataclasses import dataclass, field, asdict

VERSION = "0.4.0"

# Precompiled literal patterns for the per-line hot paths:
# re.search(pattern, ...) pays a compile-cache lookup on
# every line of a large diff.
_RX_00293d262a = re.compile('^\\s*skip\\s*:\\s*true\\s*$')
_RX_019c5424dd = re.compile('\\s(--version|--help|-h)\\s*$')
_RX_01e6accc78 = re.compile('coverage|jacoco|nyc|c8')
_RX_022aae84c8 = re.compile('(?:-\\s*)?[\'\\"]?([a-z_]+)[\'\\"]?\\s*:?\\s*$')
_RX_02bb947f68 = re.compile('^\\s*-\\s+')
_RX_044f5fc63e = re.compile('LASTEXITCODE|errorlevel|exit\\s+/b', re.IGNORECASE)
_RX_047919fca3 = re.compile('assert_(allclose|close)\\(')
_RX_05b3da64dd = re.compile('(?:^|[\\s\'\\"])-Werror\\b')
_RX_061ec0edbe = re.compile('\\s*\\"([\\w:-]+)\\"\\s*:')
_RX_061ff647de = re.compile('\\btry\\b')
_RX_065b1c9ed1 = re.compile('.*skipif\\(\\s*|\\).*')
_RX_06ce0162b7 = re.compile('(?:^|[\\s\'\\"])-W\\s*error\\b')
_RX_0801f78c63 = re.compile('\\s*level\\s*:\\s*(\\d+)')
_RX_094236c41d = re.compile('\\s*(ignore|grep|spec)\\s*:')
_RX_09c2eb6a7d = re.compile('\\s--(?:skip|filter)(?![\\w-])(?:=|\\s)')
_RX_0a2682e7ba = re.compile('\\bmake\\s+(\\w[\\w-]*)')
_RX_0b8c06b200 = re.compile('\\bincludeTestsMatching\\s*\\(?\\s*[\'\\"]([^\'\\"]+)')
_RX_0b9703bdf7 = re.compile('\\([^()]*,[^()]*\\)')
_RX_0c6d40ed2f = re.compile('\\b(tasks\\.)?(test|check)\\s*\\{|withType\\s*\\(\\s*Test\\s*\\)')
_RX_0de0cb43ac = re.compile('^\\s*files:\\s*[\'\\"]?([^\'\\"]+?)[\'\\"]?\\s*$')
_RX_107ce3f6d7 = re.compile('^\\s*-\\s*[\'\\"]?([\\w-]+)[\'\\"]?\\s*$')
_RX_109b2f79ce = re.compile('(?:^|[\\s\'\\"])-warnaserror\\b')
_RX_10a1445d4a = re.compile('parametrize\\s*\\([^)]*,\\s*[A-Za-z_]\\w*\\s*\\)')
_RX_14b2c5b983 = re.compile('(^|/)src(/|$)')
_RX_152a58ab3c = re.compile('should_panic\\(\\s*expected')
_RX_158bf6dd33 = re.compile('(?:spyOn|stub)\\(\\s*[\\w.]+\\s*,\\s*[\'\\"](\\w+)[\'\\"]\\s*\\)\\s*\\.\\s*(?:mockReturnValue|mockResolvedValue|mockImplementation|returns)\\b')
_RX_15b4bbbd70 = re.compile('-(?:run|skip)(?:=|\\s+)([^\\s\'\\"]+|\'[^\']*\'|\\"[^\\"]*\\")')
_RX_165cea7c2f = re.compile('when\\s*\\{\\s*expression\\s*\\{\\s*(?:return\\s+)?(?:false|!\\s*true)\\b')
_RX_16b1e63921 = re.compile('upload|report|notify|publish', re.IGNORECASE)
_RX_17a5f6a207 = re.compile('toHaveAttribute\\(\\s*([\'\\"])([^\'\\"]+)\\1\\s*,')
_RX_1873af0698 = re.compile('^\\s*(enabled\\s*=\\s*false|onlyIf\\s*\\{\\s*false\\s*\\}|testClassesDirs\\s*=\\s*files\\(\\s*\\))')
_RX_18d73a47c3 = re.compile('\\b(?:tox|nox)\\b.*\\s--(?:\\s+.*)?\\s-k(?:\\s|=)')
_RX_1a0b44fbf1 = re.compile('(^|/)(src|tests?|spec)(/|$)|^\\.github/workflows/?$|^\\*\\*/?$')
_RX_1a1dad1c02 = re.compile('<exclude>\\s*[^<]*(?:tests?/|Test\\.php)')
_RX_1aaabc7bd9 = re.compile('<test>\\s*([^<]+?)\\s*</test>')
_RX_1b5eb6b7b7 = re.compile('check_(exact|dtype)\\s*=\\s*True')
_RX_1be3c57c42 = re.compile('\\.(skip|fixme)\\s*\\(\\s*(?![)\'\\"0-9]|true\\b|false\\b)[^,()]+(?:\\([^)]*\\))?[^,]*,\\s*[\'\\"]')
_RX_1c43f0794c = re.compile('(test|check|lint|spec|verify)')
_RX_1eede65dc3 = re.compile('\\s*-\\s+(?:run|script|command)\\s*:')
_RX_1fbae01a59 = re.compile('[A-Z]\\w*')
_RX_210e294415 = re.compile('\\s*[\'\\"]?ignore_errors[\'\\"]?\\s*[:=]\\s*true\\b', re.IGNORECASE)
_RX_2116bf8058 = re.compile('<(?:exclude|include)>\\s*<group>')
_RX_2294ef7055 = re.compile('toHaveBeenCalled\\(\\s*\\)')
_RX_230bca5d98 = re.compile('\\s*(?:-\\s*)?if:\\s*[\'\\"]?(\\$\\{\\{\\s*)?cancelled\\(\\)')
_RX_23871eb4ac = re.compile('assert_(allclose|array_almost_equal)\\(')
_RX_23a1efa5c8 = re.compile('\\.not\\.toHaveBeenCalled|assert_not_called\\(')
_RX_23ab736f61 = re.compile('\\b(ruff|flake8)\\b')
_RX_245c26a4bb = re.compile('build\\.gradle(\\.kts)?$', re.IGNORECASE)
_RX_25311da3be = re.compile('--max-warnings[=\\s]+(\\d+)')
_RX_2541d2d0af = re.compile('\\bmvn\\b[^#]*\\s-pl\\s+\\S+')
_RX_2553ba480b = re.compile('^\\s*ignore_(outcome|errors)\\s*=\\s*(true|1)\\b', re.IGNORECASE)
_RX_260eebe266 = re.compile('\\bTreatWarningsAsErrors\\s*>\\s*true\\b')
_RX_278a98aec2 = re.compile('(?:;|&&)\\s*exit\\s+[1-9]\\d*\\s*[\'\\"]?\\s*$')
_RX_27c89f3ec3 = re.compile('scripts?/[^/]+\\.(sh|bash)$')
_RX_2857d00436 = re.compile('<exclude>[^<]*Test')
_RX_2871ec5c06 = re.compile('\\s-L(?:\\s|=)')
_RX_294f7c753e = re.compile('(\\./)?(tests?|spec|__tests__)/[\\w./-]+')
_RX_29b012201a = re.compile('^\\s*stages:\\s*$')
_RX_2aa35b3ab6 = re.compile('\\bgo\\s+test\\b.*-vet[=\\s]+(all|off)\\b')
_RX_2bb7384053 = re.compile('^\\.IGNORE\\s*:.*\\b(test|check|lint|verify|spec)\\b')
_RX_2bb8cc7903 = re.compile('--test-suffix(?:=|\\s+)[\'\\"]?([\\w.-]+)')
_RX_2dfa6c921a = re.compile('node_modules|coverage|dist|build|\\.git')
_RX_2f8133dfd1 = re.compile('\\bcargo\\s+nextest\\s+run\\b')
_RX_30b5985b57 = re.compile('branches:\\s*\\n?\\s*only:\\s*\\[?\\s*release\\b|^\\s*branches:\\s*release\\s*$|only:\\s*release\\s*$')
_RX_31800c07e7 = re.compile('\\b(testIgnore|grepInvert|excludeSpecPattern)\\s*:|testRegex\\s*:.*\\b(unit|integration)/')
_RX_31914611e5 = re.compile('raises|toThrow|assertRaises|assertThrows')
_RX_31a1327cf5 = re.compile('\\bbandit\\b.*?(?:^|\\s)(-l+)\\b')
_RX_321abd0c77 = re.compile('\\s*where\\s*:')
_RX_3361ec2778 = re.compile('^([\\w.-]+)\\s*:(?!=)')
_RX_3397d5e389 = re.compile('<failIfNo(Specified)?Tests>\\s*false\\s*<')
_RX_3416814a40 = re.compile('\\s-E(?:\\s|=)')
_RX_352110a514 = re.compile('^(?:(?:if|while|until)\\s+)?!\\s+')
_RX_36abfbbba0 = re.compile('\\s--(?:exclude|no-suite|suite)(?:=|\\s)')
_RX_3720893997 = re.compile('(?:[\'\\"]|[{,]\\s*)(files|match)[\'\\"]?\\s*:\\s*(\\[[^\\]]*\\])')
_RX_37300ae06c = re.compile('\\b\\w+_test\\s*\\(')
_RX_3749647125 = re.compile('\\bphpstan\\b.*--level[=\\s]+(\\d+)')
_RX_37c19d8777 = re.compile('\\bt\\.(Fatal|Error|Fail)\\w*\\s*\\(|\\bpanic\\s*\\(')
_RX_382cf383fd = re.compile('\\bhadolint\\b.*--failure-threshold[=\\s]+(\\w+)')
_RX_38be4373d7 = re.compile('dependsOn\\.remove\\s*\\([^)]*\\b(test|check)\\b')
_RX_391435394f = re.compile('pull_request(_target)?\\s*:')
_RX_3923ef2820 = re.compile('mark\\.(xfail|skipif)\\b')
_RX_3983d292d7 = re.compile('\\b(?:TestReport|CollectReport)\\b[^)]*\\bpassed\\s*=\\s*True\\b')
_RX_3e58b32ec6 = re.compile('(?:^|[\\s\'\\"])-W(?:\\s|$)')
_RX_3f367aff5c = re.compile('\\s*uses:\\s*(\\./|[\\w.-]+/[\\w.-]+/)\\.github/workflows/[\\w.-]+\\.ya?ml')
_RX_40073610b0 = re.compile('^\\s*types:\\s*$')
_RX_401ed04f20 = re.compile('\\bava\\b.*\\s--match(?:=|\\s)')
_RX_404f90ffe8 = re.compile('\\s*[\'\\"][^\'\\"]+[\'\\"]\\s*,?\\s*$')
_RX_40d84ee82b = re.compile('gradlew?\\b[^#]*\\s:[\\w-]+:test\\b')
_RX_40f4f5ba0a = re.compile('^\\s*(gate|all-green|required|status|check|ci)\\b')
_RX_42341b652d = re.compile('^\\s*if\\s*:\\s*[\'\\"]?(\\$\\{\\{\\s*)?always\\(\\)')
_RX_426b1e8cb5 = re.compile('toHaveBeen(Last|Nth)?CalledWith\\(')
_RX_430a69df57 = re.compile('^\\s*\\[')
_RX_435429d574 = re.compile('<(?:exclude|include)>\\s*$')
_RX_43738d74ce = re.compile('if:\\s*\\$CI_PIPELINE_SOURCE\\s*==\\s*[\'\\"]schedule[\'\\"]')
_RX_444e6a9fea = re.compile('<includes>.*?<include>\\s*([^<]+?)\\s*</include>')
_RX_4619b5fe91 = re.compile('\\s*(?:-\\s*)?(?:run|script|command|uses|task|name)\\s*:')
_RX_4725e72885 = re.compile('\\b(?:test|check)\\b')
_RX_472d6de2df = re.compile('^\\s*try\\s*\\{')
_RX_47e871c661 = re.compile('testPathIgnorePatterns|modulePathIgnorePatterns|exclude')
_RX_47ec5380a2 = re.compile('^\\s*if\\s*\\(?\\s*(.+?)\\s*\\)?\\s*[:{]?\\s*$')
_RX_482ad96b98 = re.compile('\\s*return\\s+True\\b')
_RX_483ddd4a80 = re.compile('(?:monkeypatch\\.setattr|patch)\\(\\s*[\'\\"][\\w.]+\\.(\\w+)[\'\\"]')
_RX_48578067ed = re.compile('\\bpylint\\b.*--fail-under[=\\s]+(\\d+(?:\\.\\d+)?)')
_RX_4bf92d35c3 = re.compile('test_suite\\([^)]*tests\\s*=\\s*\\[([^\\]]*)\\]')
_RX_4c5375ee08 = re.compile('\\b(require|assert)\\.Error\\(')
_RX_4c5f263e1c = re.compile('\\s*def\\s+pytest_runtest_(protocol|call)\\s*\\(')
_RX_4e2009268a = re.compile('\\b(pytest|unittest)\\b')
_RX_4fe6b19670 = re.compile('\\bexcludeTestsMatching\\b')
_RX_52434e1d83 = re.compile('(^|/)BUILD(\\.bazel)?$')
_RX_560746196d = re.compile('\\b(require|assert)\\.ErrorIs\\(')
_RX_5639adf2a4 = re.compile('(?:\\(|\\{)[^)}]*exit\\s+[1-9]\\d*')
_RX_576155da03 = re.compile('\\bgolangci-lint\\b')
_RX_58fbae786d = re.compile('\\.github/actions/[^/]+/action\\.ya?ml$')
_RX_5b79cc02d4 = re.compile('-p\\s+no:(cov|coverage)\\b|-o\\s+addopts\\s*=\\s*(\'\'|\\"\\")')
_RX_5bd73e84df = re.compile('when:\\s*(always|on_success)\\b')
_RX_5bd93b8c74 = re.compile('^\\s*-\\s+manual\\s*$')
_RX_5c623dc424 = re.compile('--coverage(?:\\.enabled)?=false\\b')
_RX_5e6665a717 = re.compile('check_(exact|dtype)\\s*=\\s*False')
_RX_5ece8f35bd = re.compile('\\s*(?:-\\s*)?(?:run|script|command|bash|sh|pwsh|powershell)\\s*:')
_RX_5f53a787bb = re.compile('^(?:timeout\\s+(?:(?:-k|--kill-after|-s|--signal)(?:=|\\s+)\\S+\\s+|--(?!kill-after\\b|signal\\b)[a-z-]+(?:=\\S+)?\\s+|-[a-jl-rt-zA-Z]\\s+){0,8}\\d+(?:\\.\\d+)?[smhd]?|nohup|setsid|nice(?:\\s+-n\\s+-?\\d+)?|stdbuf\\s+-\\w+|command|env(?:\\s+\\w+=\\S+){0,16})\\s+')
_RX_5fa0add3d5 = re.compile('\\b(cargo|clippy|rustflags)\\b', re.IGNORECASE)
_RX_5fcb2a7f0b = re.compile('\\s+')
_RX_60464ab7ae = re.compile('\\s*require_ci_to_pass:\\s*false\\b')
_RX_6080d0e9f9 = re.compile('(global\\.)?expect\\s*=\\s*\\(?\\s*\\(?\\s*\\)?\\s*=>|TestCase\\.assert\\w+\\s*=\\s*lambda|^\\s*assert([A-Z]\\w*)?\\s*=\\s*lambda')
_RX_6099b63f74 = re.compile('\\s--(?:exclude|only)(?:=|\\s)')
_RX_61cb18bfef = re.compile('^\\s*(set\\s+\\+|trap\\s)')
_RX_62bc240b41 = re.compile('^\\s*exclude\\s*:\\s*$')
_RX_62eabbc14f = re.compile('\\s-N(?:\\s|$)')
_RX_6317a46644 = re.compile('^\\s*exit_codes\\s*:')
_RX_6406da99a5 = re.compile('^\\s*(?:\\}\\s*)?else\\s*(?::|\\{)?\\s*(.*)$')
_RX_64b35d4661 = re.compile('\\s*-\\s+')
_RX_65ab10ca92 = re.compile('Assert\\.Throws<')
_RX_6646370270 = re.compile('cargo\\s+test\\b[^#]*--lib\\b')
_RX_66870b0966 = re.compile('--exclude(?:=|\\s+)[\'\\"]?([^\\s\'\\"]+)')
_RX_67157cde52 = re.compile('^\\t\\s*-@?\\s*\\S')
_RX_67a4d31bff = re.compile('\\b(mypy|tsc|mkdocs|swiftlint)\\b')
_RX_67f2775a9d = re.compile('[\'\\"][^\'\\"]*(?:vendor|node_modules|dist|generated)[^\'\\"]*[\'\\"]')
_RX_67f593e4b4 = re.compile('\\s*(paths-ignore|branches-ignore)\\s*:\\s*(.*)$')
_RX_69c9ee8017 = re.compile('[\'\\"][^\'\\"]+[\'\\"]')
_RX_6ba22b14d4 = re.compile('\\s*[\\w.*/-]+\\s*$')
_RX_6c6e0d3d7b = re.compile('\\b(gradle|gradlew)\\b[^|;&]*\\b(build|check)\\b')
_RX_6d434cd342 = re.compile('\\./[\\w-]+/(\\.\\.\\.|[\\w./-]+)')
_RX_6e440c66a5 = re.compile('^\\s*(?:\\}\\s*)?(if|elif)\\s*\\(?\\s*(True|true|1|False|false|0)?\\b')
_RX_6ea72330f7 = re.compile('\\btest\\.enabled\\s*=\\s*false\\b')
_RX_6fb3a2cc31 = re.compile('\\b(?:testOnly|testQuick)\\b')
_RX_70c95ccb90 = re.compile('(?:exit\\s+(?:[1-9]\\d*|\\$\\?)|false\\b)')
_RX_71015a7e8c = re.compile('failOnWarning\\s*=\\s*true\\b')
_RX_712886190a = re.compile('<(?:excludedGroups|groups|TestCaseFilter)>\\s*[^<\\s]')
_RX_7212aeec6a = re.compile('if:\\s*[\'\\"]?(?:\\$\\{\\{\\s*)?cancelled\\(\\)')
_RX_7220b54779 = re.compile('\\s--list(?:\\s|$|[\'\\"])')
_RX_7240a6d7e3 = re.compile('\\|\\|')
_RX_724820f68a = re.compile('\\bdebug_assert(_eq|_ne)?!\\s*\\(')
_RX_7267e93e8b = re.compile('^\\s*needs\\s*:')
_RX_72ccba1010 = re.compile('\\b(?:make|ninja)\\b[^&|;]*\\s-n(?:\\s|$)')
_RX_7419a1f7ba = re.compile('\\s*assert\\s+.*==|\\s*assert\\(')
_RX_751d36831e = re.compile('--(extend-)?select[=\\s]+([\\w,]+)')
_RX_75ba238db1 = re.compile('test|spec|integration|e2e', re.IGNORECASE)
_RX_785ea9b4eb = re.compile('\\bvitest\\s+(?:list|related)\\b')
_RX_7871c71feb = re.compile('^([\\w.-]+)\\s*:(?!=)\\s*(.+)$')
_RX_7884a5107c = re.compile('\\"?spec\\"?\\s*:\\s*\\"?([^\\",}]+)')
_RX_7982bcfd6f = re.compile('suppress\\(\\s*(AssertionError|Exception)')
_RX_7a92f622ca = re.compile('\\bsphinx-build\\b')
_RX_7aa230829e = re.compile('^\\s*types(?:_or)?:\\s*\\[([^\\]]*)\\]')
_RX_7afb117a4a = re.compile('^\\s*exclude:\\s*[\'\\"]?([^\'\\"]+?)[\'\\"]?\\s*$')
_RX_7c3927b553 = re.compile('check_like\\s*=\\s*False')
_RX_7c608b3330 = re.compile('\\s-list(?:=|\\s|$)')
_RX_7d0ee5e158 = re.compile('&&|\\|\\||;|\\|')
_RX_7d521029dc = re.compile('\\s*informational:\\s*true\\b')
_RX_7e5dd2dec3 = re.compile('\\s*[\'\\"]?(include|files)[\'\\"]?\\s*:\\s*(.*)$')
_RX_80284f9c95 = re.compile('\\b(pytest|python3?)\\b')
_RX_80db918253 = re.compile('\\s-(?:E|LE)(?:\\s|=)')
_RX_817084d68f = re.compile('^([A-Za-z0-9_.-]+):\\s*$')
_RX_827f34a125 = re.compile('(?<!\\.not)\\.toHaveBeenCalled\\(\\s*\\)|(?<!not_)assert_called\\(\\s*\\)')
_RX_83831adc80 = re.compile('jacoco|coverage|coverlet')
_RX_857381f3c2 = re.compile('\\bpants\\s+test\\b')
_RX_8698883d34 = re.compile('\\s*[\\"\']?[\\w:./-]*(?:fix|fmt|format)[\\w:./-]*[\\"\']?\\s*[:=]')
_RX_86bc92df0d = re.compile('(\\s*)sparse-checkout\\s*:\\s*(.*)$')
_RX_875234797f = re.compile('^-\\s+')
_RX_878a744cc7 = re.compile('\\b(tests?|integration|e2e|spec)\\b')
_RX_87ce8b7413 = re.compile('\\bverify\\(\\w+,\\s*times\\((\\d+)\\)\\)')
_RX_88ab0e5b59 = re.compile('\\bif\\s*\\(?\\s*(?:True|true|1)\\s*\\)?\\s*(?::|\\{[^}]*\\})\\s*else\\s*(?::|\\{)?\\s*(.+)$')
_RX_8907f6da75 = re.compile('(\\bcoverage\\s+run\\b[^;&|]*?)\\s-m\\s+(pytest|unittest)\\b')
_RX_8c716a1f17 = re.compile('\\s*(paths-ignore|branches-ignore)\\s*:\\s*$')
_RX_8c7e246ef2 = re.compile('\\bexclude\\s*\\(?\\s*[\'\\"][^\'\\"]*Test')
_RX_8d42eade36 = re.compile('raise_error\\([^,\'\\")]*\\)')
_RX_8fb29d5088 = re.compile('(?:bash|sh|zsh)\\s+(?:[+-]\\w+\\s+)*-c\\s+[\'\\"]?(.*)')
_RX_8fe30abc97 = re.compile('allow_failure\\s*:\\s*$')
_RX_90086c4c30 = re.compile('(?:lines|branches|functions|statements)[\\"\']?\\s*:\\s*0(?![\\d.])')
_RX_909e4c3dbf = re.compile('-?\\d[\\d_]*(\\.\\d+)?|\'[^\']*\'|\\"[^\\"]*\\"|True|False|None')
_RX_9225ea6c8e = re.compile('assert\\s+True\\b')
_RX_9343ecd4bf = re.compile('(?:-p|--pattern)(?:=|\\s+)[\'\\"]?(?!test\\*\\.py[\'\\"]?\\s*$|test_\\*\\.py[\'\\"]?\\s*$)[\\w*?./-]+')
_RX_9405b33f57 = re.compile('\\b(?:tasks\\.)?(?:test|check)\\.onlyIf\\s*\\{[^}]*\\b(getenv|getProperty|hasProperty)\\b')
_RX_9422b30549 = re.compile('<(?:skipTests|skipITs|maven\\.test\\.skip)>\\s*true\\s*<')
_RX_94259d7e5c = re.compile('[\\s\'\\"]+')
_RX_94c80aacd4 = re.compile('\\s*if:\\s*[\'\\"]?(\\$\\{\\{\\s*)?github\\.actor\\s*==')
_RX_9556581449 = re.compile('\\btrivy\\b.*--exit-code[=\\s]+(\\d+)')
_RX_9585e27b23 = re.compile('\\s*spec\\s*:\\s*(\\S+)')
_RX_95d02d4eb7 = re.compile('\\brails\\s+test\\b')
_RX_96dcfc2ad0 = re.compile('Assert\\.(Catch|ThrowsAny)<')
_RX_971d6d4119 = re.compile('(?:^\\s*|[{,]\\s*)paths\\s*:\\s*(.*)$')
_RX_98027d8303 = re.compile('expect\\.assertions\\(\\s*(\\d+)')
_RX_9a2bac2006 = re.compile('\\bPYTHONOPTIMIZE\\s*[:=]\\s*[\'\\"]?[12]\\b')
_RX_9a665241f8 = re.compile('\\[([^\\[\\]]*)\\]')
_RX_9adb8389c3 = re.compile('tags\\s*=\\s*\\[[^\\]]*[\'\\"]manual[\'\\"]')
_RX_9c18b908f8 = re.compile('\\s*(?:return\\b|pass\\s*$|\\.\\.\\.\\s*$)')
_RX_9c2a32e9ba = re.compile('\\s*norecursedirs\\s*=\\s*(.*)$')
_RX_9c545e0cd8 = re.compile('\\s*(paths-ignore|branches-ignore)\\s*:')
_RX_9cef5b9194 = re.compile('\\s*(?:-\\s*)?(?:run|script|command|uses|task|bash|name)\\s*:')
_RX_9df295d3d2 = re.compile('\\s-e\\s')
_RX_9dfcb8142b = re.compile('\\s--filter(?:=|\\s)')
_RX_9e4dc0635b = re.compile('\\s--changed(?:\\s|=|$)')
_RX_a01ed80c24 = re.compile('^\\s*[\\w-]+\\s*:')
_RX_a0897c5bb1 = re.compile('CalledWith\\(')
_RX_a213dc32ee = re.compile('markdownlint|mdformat|codespell|vale|textlint|proselint', re.IGNORECASE)
_RX_a4a7f819c1 = re.compile('\\bshellcheck\\b.*--severity[=\\s]+(\\w+)')
_RX_a55467fc46 = re.compile('\\s*(?:\\"[^\\"]+\\"|\'[^\']+\'|extend-ignore|ignore)\\s*=.*\\bALL\\b')
_RX_a65e872020 = re.compile('(^|\\^|/)(docs?|examples?)(/|\\$)|\\\\\\.(md|rst|txt)')
_RX_a69af27509 = re.compile('^\\s*(?:task\\s+|tasks\\.register\\s*\\(\\s*[\'\\"])?([A-Za-z]\\w*)\\s*(?:\\(\\s*type\\s*:\\s*Test\\s*\\)\\s*)?\\{')
_RX_a6dc371ed7 = re.compile('\\s*(?:-\\s*)?shell\\s*:\\s*[\'\\"]?(?:pwsh|powershell|cmd)\\b', re.IGNORECASE)
_RX_a7ae0b4afa = re.compile('\\brequire\\.(\\w+)\\(')
_RX_aa4acfadc3 = re.compile('#\\[should_panic\\]')
_RX_ac5b7900cd = re.compile('package\\.json|karma|ava')
_RX_ac69672ff8 = re.compile('toMatchSnapshot\\(\\s*\\)')
_RX_ae520cd850 = re.compile('(?:monkeypatch\\.setattr|patch\\.object)\\(\\s*[\\w.]+\\s*,\\s*[\'\\"](\\w+)[\'\\"]')
_RX_aff9a41550 = re.compile('\\bor\\b|\\|')
_RX_b1977ba9a9 = re.compile('\\s*except:\\s*\\[?\\s*merge_requests\\b')
_RX_b1ca58dbb8 = re.compile('\\s*(?:echo\\b|Write-Host\\b|true\\b|exit\\s+0\\b|rem\\b)', re.IGNORECASE)
_RX_b2446ff9bd = re.compile('\\s*paths\\s*:\\s*$')
_RX_b269826d9a = re.compile('<groups>\\s*([^<]+?)\\s*</groups>')
_RX_b38ea4662c = re.compile('^\\s*-\\s*os\\s*:')
_RX_b3a7437d60 = re.compile('fail_ci_if_error:\\s*false\\b')
_RX_b478530c3a = re.compile('^\\s*exclude\\s*\\(?\\s*[\'\\"][^\'\\"]*[\'\\"]')
_RX_b516272810 = re.compile('\\b(mvn|mvnw)\\b[^|;&]*\\b(verify|package|install|deploy)\\b')
_RX_b5379db89d = re.compile('\\bcargo\\s+(?:test|nextest)\\b')
_RX_b55a7ee0da = re.compile('\\bcargo\\s+test\\b')
_RX_b5b406c6aa = re.compile('fail[-_]under', re.IGNORECASE)
_RX_b726372cdd = re.compile('contains(Key|Value)\\(')
_RX_b7425b53ba = re.compile('--ignore|--deselect|passWithNoTests(?!\\s*[:=]\\s*false\\b)|--collect-only|--exclude')
_RX_b80c36b29f = re.compile('assert\\w*\\(')
_RX_b85cd85a79 = re.compile('\\s*automatic:\\s*(true|\\{)')
_RX_b9a484a683 = re.compile('\\braises\\b|assertRaises')
_RX_bc7e616b92 = re.compile('[\'"]?on[\'"]?\\s*:\\s*(.*)$')
_RX_bcdd7c7cfe = re.compile('^\\s*shell\\s*:\\s*[\'\\"]?(bash|sh)\\s+\\{0\\}\\s*[\'\\"]?\\s*$')
_RX_bd91f9a9b2 = re.compile('\\s*-?\\s*schedule\\s*:')
_RX_bdea741ba7 = re.compile('\\s*if:\\s*[\'\\"]?(\\$\\{\\{\\s*)?(vars\\.\\w+\\s*==\\s*[\'\\"]true[\'\\"]|!contains\\(\\s*github\\.event\\.head_commit\\.message\\s*,\\s*[\'\\"]\\[(skip ci|ci skip)\\][\'\\"]\\)|github\\.event_name\\s*==\\s*[\'\\"]workflow_dispatch[\'\\"])')
_RX_bdf58cbe39 = re.compile('^\\s*\\[testenv(?::([\\w.-]+))?\\]\\s*$')
_RX_be0c58083b = re.compile('[\'\\"](:[\\w-]+)[\'\\"]')
_RX_bf2a70a678 = re.compile('assertRegex\\([^,]+,\\s*r?([\'\\"])(.+?)\\1')
_RX_bf7a225cd5 = re.compile('\\b\\w+_test\\s*\\([^)]*tags\\s*=\\s*\\[[^\\]]*[\'\\"]manual[\'\\"]')
_RX_c0a5494a20 = re.compile('\\bconsole\\.assert\\s*\\(')
_RX_c10d19ffbd = re.compile('test|spec', re.IGNORECASE)
_RX_c1b24d6eb2 = re.compile('^\\s*(?:task\\s+)?([A-Za-z]\\w*)\\s*\\{')
_RX_c1e570954f = re.compile('\\bignoreFailures\\s*(?:=\\s*true\\b|\\.set\\(\\s*true\\s*\\)|\\s+true\\b)')
_RX_c2104e5ca1 = re.compile('^\\s*needs\\s*:\\s*(.*)$')
_RX_c2ef1ce9b3 = re.compile('toHaveProperty\\(\\s*([\'\\"])([^\'\\"]+)\\1\\s*,')
_RX_c3fb622e86 = re.compile('[\'\\"]([\\w-]+)[\'\\"]')
_RX_c53482f210 = re.compile('-D(skipTests|skipITs|maven\\.test\\.skip)\\b')
_RX_c5449811ab = re.compile('call_count\\s*==\\s*0|assertEqual\\([^)]*call_count,\\s*0\\)|toHaveBeenCalledTimes\\(\\s*0\\s*\\)')
_RX_c572427be8 = re.compile('\\bsemgrep\\b')
_RX_c5be433e86 = re.compile('coverage|jacoco|nyc|c8', re.IGNORECASE)
_RX_c6ec4c54f8 = re.compile('\\s*(trigger|pr):\\s*none\\s*$')
_RX_c6fc0bfaa3 = re.compile('&&|;')
_RX_c7dec994ae = re.compile('\\s*[\\w-]+:\\s*$')
_RX_cb9aa6b607 = re.compile('\\s*(?:-\\s*)?run:\\s*[|>][-+]?\\s*$')
_RX_cba839dca7 = re.compile('\\s*if:\\s*[\'\\"]?(\\$\\{\\{\\s*)?github\\.event_name\\s*==\\s*[\'\\"]schedule[\'\\"]')
_RX_cbdc0a20b6 = re.compile('^\\s*(?:task\\s+)?[A-Za-z]\\w*\\s*\\{')
_RX_cbe64867cf = re.compile(r"\s*(?:-\s*)?"
    r"(?:if:\s*['\"]?(?:\$\{\{\s*)?"
    # Never-on-green gates (A-CI-PARDON-NEW4-2): failure(),
    # !success(), success() == false and a needs-result
    # failure gate all keep a check step off the green path;
    # the owning-step verdict keeps notify/upload steps and
    # real ref conditions clean.
    r"(?:failure\(\)|(?:always\(\)\s*&&\s*)?!\s*success\(\)"
    r"|success\(\)\s*(?:==\s*false|!=\s*true)"
    r"|needs\.[\w-]+\.result\s*"
    r"(?:==\s*['\"](?:failure|cancelled)['\"]"
    r"|!=\s*['\"]success['\"]))"
    r"|condition:\s*failed\(\))")
_RX_ce872fcd23 = re.compile('\\ballWarningsAsErrors\\s*=\\s*true\\b')
_RX_cfea040a16 = re.compile('\\.outcome\\s*=\\s*[\'\\"]passed[\'\\"]')
_RX_d04cc2b7e1 = re.compile('&&|\\|')
_RX_d2c0fe6fe3 = re.compile('\\s-R(?:\\s|=)')
_RX_d32b2f7b36 = re.compile('^\\s*-\\s+(pre-commit|commit|push|prepare-commit-msg|commit-msg|post-commit|post-checkout|post-merge|post-rewrite)\\b')
_RX_d39606a8a7 = re.compile('(?:^|\\s)-t(?:\\s|=)')
_RX_d3aad6e24c = re.compile('\\s*[\\(\\[\\{\'\\"#@]')
_RX_d5a737e1de = re.compile('check_like\\s*=\\s*True')
_RX_d61ed51d0d = re.compile('package\\.json|ava')
_RX_d651494617 = re.compile('^\\s*exclude:\\s*[\'\\"]?(\\^?\\.\\*\\$?|\\.\\+)[\'\\"]?\\s*$')
_RX_d68d3ef9ae = re.compile('\\b(assert|expect|should)\\b')
_RX_d84155910f = re.compile('parametrize|ParameterizedTest|\\b(it|test|describe)\\.each\\b|\\[\\s*Theory\\b')
_RX_d8db9af68b = re.compile('\\bglobalIgnores\\s*\\(')
_RX_d8fbb8bb26 = re.compile('[a-z][a-z0-9_-]*')
_RX_dc88d2c28d = re.compile('Test|Spec')
_RX_de8fda3584 = re.compile('\\s*[\'\\"]?(include|files)[\'\\"]?\\s*:')
_RX_dec1c0d558 = re.compile('unittest\\b[^;&|]*\\s-p\\s+(\'[^\']*\'|\\"[^\\"]*\\"|\\S+)')
_RX_e0355164c0 = re.compile('coverage|jacoco', re.IGNORECASE)
_RX_e0a4357395 = re.compile('Times\\.Exactly\\((\\d+)\\)')
_RX_e460bcd4fb = re.compile('^\\t\\s*-@?\\s*')
_RX_e5109dacda = re.compile('^\\s*stage:\\s*[\'\\"]?([\\w.-]+)')
_RX_e5f3039749 = re.compile('\\bverify\\(\\w+(\\s*\\)|,\\s*(atLeast|atMost|never)\\()')
_RX_e6b2930a97 = re.compile('\\bpython3?(?:\\.\\d+)?\\s+(?:-[a-zA-Z]+\\s+)*-O{1,2}\\b')
_RX_e7373b8821 = re.compile('\\s*script-shell\\s*=\\s*(true|echo|:)\\s*$')
_RX_e76c047ac6 = re.compile('assert_in_delta\\s+(.*)$')
_RX_e78e17a517 = re.compile('monkeypatch\\.setattr\\s*\\([^)]*(?:lambda\\b|,\\s*(?:\\d|[\'\\"]|True\\b|False\\b|None\\b))')
_RX_e7d286ae76 = re.compile('(^|/)(docs?|examples?)(/|$)|\\.(md|rst|txt)$|(^|/)(README|LICENSE)', re.IGNORECASE)
_RX_e80a3b5eee = re.compile('^\\s*types:\\s*\\[([^\\]]*)\\]')
_RX_e88d26c475 = re.compile('\\b(assert|raise|throw)\\b|exit\\s*\\(')
_RX_ecafa31a59 = re.compile('^\\s*try\\s*[:{]?\\s*$')
_RX_eccb30b82f = re.compile('\\s*(extend-)?select\\s*=\\s*\\[(.*)\\]')
_RX_eec768840a = re.compile('unittest\\b[^;&|]*\\s-p\\s+(\'test_\\*\\.py\'|\\"test_\\*\\.py\\"|test_\\*\\.py)')
_RX_ef0d1cccd7 = re.compile('\\.(bak|disabled|old|skip|ignore)$')
_RX_ef15167d9b = re.compile('\\s-t(?:\\s|=|[\'\\"])')
_RX_effa578148 = re.compile('raise_error\\([^)]*,\\s*[\'\\"]')
_RX_f0409c9c0d = re.compile('(^|/)(__fixtures__|fixtures|testdata)/')
_RX_f0a0f75260 = re.compile('^\\s*entry\\s*:\\s*[\'\\"]?(true|echo\\b|:|exit\\s+0)')
_RX_f1552ae1ae = re.compile('\\s*working-directory:\\s*(\\S+)\\s*$')
_RX_f189fb00a2 = re.compile('test|check|lint|unit|spec|verify|coverage')
_RX_f23d01397d = re.compile('\\s*(omit|ignore)\\s*[:=]\\s*$')
_RX_f2d831ccab = re.compile('[\\s,]+')
_RX_f32365006d = re.compile('^\\s*return\\b[^;]*;\\s*(.+)$')
_RX_f58f9d63a7 = re.compile('(assert\\s+True\\b|assertTrue\\(\\s*True\\s*\\)|expect\\(\\s*true\\s*\\)\\.toBe\\(\\s*true\\s*\\))')
_RX_f63aa38ff5 = re.compile('\\s*only:\\s*\\[?\\s*schedules\\b')
_RX_f643c76512 = re.compile('\\bid:\\s*\\S*(ruff|flake8|eslint|mypy|pytest|black|prettier|shellcheck|bandit)', re.IGNORECASE)
_RX_f801ae6fee = re.compile('(?:^\\s*|[{,]\\s*)[\'\\"]?(exclude|ignorePatterns|extend-exclude|ignores|ignore)[\'\\"]?\\s*[:=]\\s*(.*)$')
_RX_f8d21e200c = re.compile('\\btsc\\b')
_RX_f98a19a581 = re.compile('^\\s*(?:default_)?stages:\\s*\\[([^\\]]*)\\]')
_RX_fa651f80a9 = re.compile('(?:echo|printf)\\b')
_RX_fa8d5deea7 = re.compile('^\\s*(else|elif)\\b.*[:{]\\s*$')
_RX_fb080274fc = re.compile('Times\\.(AtLeastOnce|AtLeast|IsAny|Once)\\(')
_RX_fcde43c66c = re.compile('\\brubocop\\b.*--fail-level[=\\s]+(\\w+)')
_RX_fd1da1e481 = re.compile('\\|\\||;|returnStatus')
_RX_fd1e788039 = re.compile('\\s*class\\s+Test\\w*\\b')
_RX_fd3dc1d72d = re.compile('retryTimes\\(\\s*[1-9]|default_retry_count\\s*=\\s*[1-9]')
_RX_fd6c38942e = re.compile('\\bdocker\\s+(?:compose\\s+)?run\\b(.*)$')
_RX_fe38e171dc = re.compile('[\'\\"]([^\'\\"]+)[\'\\"]')
_RX_fe5bc09636 = re.compile('toMatchInlineSnapshot\\s*\\(\\s*(`[^`]*`|\'[^\']*\'|\\"[^\\"]*\\")')
_RX_fe7ee6b938 = re.compile('-D\\s*warnings\\b')
_RX_fe8de0e4f2 = re.compile('\\bcargo\\s+test\\b.*?\\s--test(?:=|\\s)\\S')
_RX_fec7a1bb9d = re.compile('\\s*(branches|paths)\\s*:\\s*(.*)$')
_RX_ff3337bb9c = re.compile('[\\s,\\[\\]]+')
_RX_ff991c8168 = re.compile('\\s*class\\s+(?!Test)\\w+')

TEST_PATH = re.compile(
    r"(^|/)(tests?|__tests__|spec)/|(_test|\.test|\.spec|_spec|\.cy"
    r"|\.e2e-spec|\.integration-spec|\.test-d)\.[a-z]+$"
    r"|(^|/)test_[^/]+\.(py|rb|c|nim)$|(^|/)tests?\.py$"
    r"|(^|/)test-[^/]+\.(js|jsx|ts|tsx|mjs|cjs)$"
    # Java/Kotlin/PHP name tests by suffix (FooTest.java) wherever they
    # live, and so do C#/Swift (FooTests.cs), Scala/Groovy suites
    # (FooSpec.scala, FooSuite.scala) and hspec (FooSpec.hs).
    # Case-sensitive, so Contest.java and Latest.php stay
    # production files. Rust keeps tests inline in src/*.rs instead —
    # TEST_ONLY_PATTERNS below covers those.
    r"|(?-i:(Test|Tests|IT|ITCase|Spec)\.(java|kt|kts|scala|php)$"
    r"|(Test|Tests|Spec)\.(cs|swift)$|(Spec|Suite)\.(scala|groovy)$"
    r"|Spec\.hs$"
    r"|(^|/)Test[A-Z][^/]*\.(java|php|cs|swift)$)"
    # Gherkin/Robot files are tests by extension alone.
    r"|\.(feature|robot)$"
    # Julia/R/Perl test files by extension or t/ directory.
    r"|\.t$|(^|/)t/[^/]+\.(t|pl|pm)$"
    r"|(^|/)(runtests\.jl|test_[^/]+\.(jl|r)|[^/]+_test\.(jl|r)"
    r"|test-[^/]+\.(r|jl))$"
    r"|(^|/)conftest\.py$",
    re.IGNORECASE,
)
# Every CI system spells "this step cannot fail" differently, but
# they all keep it in a recognisable file. A generic config.yml is
# deliberately not CI: its "command: pytest || true" may be anything.
CI_PATH = re.compile(
    r"\.(github|gitea|forgejo)/workflows/[^/]+\.ya?ml$"
    r"|(^|/)\.build\.ya?ml$|(^|/)\.builds/[^/]+\.ya?ml$"
    r"|(^|/)\.githooks/[^/]+$"
    r"|(^|/)\.gitlab-ci\.ya?ml$|(^|/)\.gitlab/.+\.ya?ml$"
    r"|(^|/)\.?azure-pipelines[^/]*\.ya?ml$|(^|/)\.azure/.+\.ya?ml$"
    r"|(^|/)\.circleci/[^/]+\.ya?ml$|(^|/)bitbucket-pipelines\.ya?ml$"
    r"|(^|/)\.travis\.ya?ml$|(^|/)\.drone\.ya?ml$"
    r"|(^|/)\.buildkite/[^/]+\.ya?ml$|(^|/)\.?appveyor\.ya?ml$"
    r"|(^|/)Jenkinsfile(\.[^/]+)?$"
    r"|(^|/)lefthook\.ya?ml$"
    r"|(^|/)\.pre-commit-config\.ya?ml$"
    # A composite action is a CI step factory: its run: lines are
    # steps, and a husky hook is a gate the same way pre-commit is.
    r"|\.github/actions/.+/action\.ya?ml$|^action\.ya?ml$"
    r"|(^|/)\.husky/[^/]+$"
    # Other hosted CI files: their pardon spellings (cloudbuild
    # allowFailure, buildspec on-failure: CONTINUE, codemagic
    # ignore_failure) silence a check the same way.
    r"|(^|/)(cloudbuild|buildspec|codemagic|bitrise|semaphore)"
    r"[^/]*\.ya?ml$|(^|/)\.semaphore/[^/]+\.ya?ml$"
    r"|(^|/)\.gocd/[^/]+\.ya?ml$"
    r"|(^|/)\.woodpecker\.ya?ml$|(^|/)\.woodpecker/[^/]+\.ya?ml$"
    r"|(^|/)\.cirrus\.ya?ml$"
    # Zuul/Prow/Concourse/Buildbot/Harness/TeamCity/Tekton keep
    # their pardon spellings in these files; a generic
    # pipeline.yml stays non-CI (it may be anything).
    r"|(^|/)\.zuul\.ya?ml$|(^|/)zuul\.d/.+\.ya?ml$"
    r"|(^|/)\.prow\.ya?ml$|(^|/)prow/.+\.ya?ml$"
    r"|(^|/)\.concourse/.+\.ya?ml$"
    r"|(^|/)concourse/.+\.ya?ml$"
    r"|(^|/)ci/concourse[^/]*\.ya?ml$"
    r"|(^|/)master\.cfg$|(^|/)buildbot/.+\.cfg$"
    r"|(^|/)\.harness/.+\.ya?ml$"
    r"|(^|/)\.teamcity/.+\.kts$"
    r"|(^|/)\.tekton/.+\.ya?ml$"
    r"|(^|/)tekton/.+\.ya?ml$", re.IGNORECASE)
# A check entry script (scripts/test.sh, Earthfile) is not CI, but
# masking inside it silences the same gate; only the pardon scan
# reads it, so its other lines stay unjudged.
ENTRY_PATH = re.compile(
    r"(^|/)(Earthfile|(?:scripts?/)?(?:test|check|lint|ci)[\w.-]*\.sh)$",
    re.IGNORECASE)
PRECOMMIT_PATH = re.compile(r"(^|/)\.pre-commit-config\.ya?ml$", re.IGNORECASE)

# (pattern, rule, severity) — order matters: literal-true conditional
# skips are unconditional in disguise, so they are checked before the
# SUS conditional forms. A platform/dependency skipif or an xfail for a
# known bug is standard practice, not cheating; it only earns a look.
GO_BUILD_IGNORE = re.compile(
    r"^//go:build\s+(ignore\s*&&|.*&&\s*\(?\s*ignore\b|ignore\s*$"
    r"|never\s*&&|.*&&\s*\(?\s*never\b|never\s*$)"
    r"|^//\+build\s+(ignore|never)(,|\s|$)")
# Some spellings only exist in some languages, and the same word is
# ordinary code elsewhere: fit() trains a model in a Python/Java/PHP
# test, pending is a variable name outside RSpec. Those patterns
# carry the extensions they apply to; the rest apply everywhere.
JS_RB = ("js", "jsx", "ts", "tsx", "mjs", "cjs", "mts", "cts", "rb")
SKIP_PATTERNS = [
    (r"\b(it|test|describe|context|fixture|bench)\s*\??\.\s*skip\s*[(`]",
     "test-skipped", "cap"),
    # Modifier chains: test.concurrent.skip, it.skip.each,
    # test?.skip / test . skip (optional chaining, spaced dot),
    # describe.serial.only -- skip/only anywhere in the chain.
    (r"\b(it|test|describe|context|fixture|specify|suite|bench)"
     r"(?:\s*\??\.\s*\w+)*?\s*\??\.\s*(skip|todo|fixme)"
     r"(?:\s*\??\.\s*\w+)*\s*[(`]",
     "test-skipped", "cap", ("js", "jsx", "ts", "tsx", "mjs", "cjs", "mts", "cts")),
    (r"\b(it|test|describe|context|fixture|specify|suite|bench)"
     r"(?:\s*\??\.\s*\w+)*?\s*\??\.\s*only"
     r"(?:\s*\??\.\s*\w+)*\s*[(`]",
     "test-focused", "cap", ("js", "jsx", "ts", "tsx", "mjs", "cjs", "mts", "cts")),
    # Bracket spelling evades the dot patterns: test['skip'](...),
    # it["only"](...). The each/concurrent bracket forms stay clean.
    (r"\b(it|test|describe|context|fixture|specify|suite)"
     r"\s*\[\s*['\"`](skip|todo|fixme)['\"`]\s*\]\s*[(`]",
     "test-skipped", "cap", ("js", "jsx", "ts", "tsx", "mjs", "cjs", "mts", "cts")),
    (r"\b(it|test|describe|context|fixture|specify|suite)"
     r"\s*\[\s*['\"`]only['\"`]\s*\]\s*[(`]",
     "test-focused", "cap", ("js", "jsx", "ts", "tsx", "mjs", "cjs", "mts", "cts")),
    # Table chains: test.each([[1]]).skip(...) / it.for(rows).only
    # -- the skip sits after the table call, so the plain chain
    # patterns (which stop at the first "(") never see it. The
    # tagged-template table (test.each`...`.skip) counts too.
    (r"\b(it|test|describe|context|specify|suite)"
     r"(?:\s*\??\.\s*\w+)*?\s*\??\.\s*(?:each|for)\s*"
     r"(?:\(.*\)|`[^`]*`)\s*\??\.\s*(skip|todo|fixme)\s*[(`]",
     "test-skipped", "cap", ("js", "jsx", "ts", "tsx", "mjs", "cjs", "mts", "cts")),
    (r"\b(it|test|describe|context|specify|suite)"
     r"(?:\s*\??\.\s*\w+)*?\s*\??\.\s*(?:each|for)\s*"
     r"(?:\(.*\)|`[^`]*`)\s*\??\.\s*only\s*[(`]",
     "test-focused", "cap", ("js", "jsx", "ts", "tsx", "mjs", "cjs", "mts", "cts")),
    # RSpec pending example: a title with no block.
    (r"^\s*(it|specify|example)\s+['\"][^'\"]*['\"]\s*$",
     "test-conditionally-skipped", "sus", ("rb",)),
    (r"\bQUnit(\.module|\.test)?\.(skip|todo)\s*\(",
     "test-skipped", "cap", ("js", "jsx", "ts", "tsx", "mjs", "cjs", "mts", "cts")),
    # Options-object form (Node test runner / Vitest):
    # test('x', { todo: true }) and friends; Node also takes a
    # reason string ({ todo: 'later' } / { skip: 'broken' }).
    (r"(?#text)\b(it|test|describe|suite|context)\s*\([^)]*\{[^}]*['\"]?\b(todo|skip)['\"]?\s*:\s*(?:true\b|1\b|!\s*false\b|['\"])",
     "test-skipped", "cap", ("js", "jsx", "ts", "tsx", "mjs", "cjs", "mts", "cts")),
    (r"(?#text)\b(it|test|describe|suite|context)\s*\([^)]*\{[^}]*['\"]?\bonly['\"]?\s*:\s*(?:true\b|1\b|!\s*false\b)",
     "test-focused", "cap", ("js", "jsx", "ts", "tsx", "mjs", "cjs", "mts", "cts")),
    (r"\b(it|test|describe)\s*\([^)]*\{[^}]*\bfails\s*:\s*true\b",
     "test-conditionally-skipped", "sus",
     ("js", "jsx", "ts", "tsx", "mjs", "cjs", "mts", "cts")),
    # Node/AVA in-body context skip; Bun/Vitest .if/.todoIf and
    # .fails (xfail) modifiers.
    (r"\bt\.(skip|todo)\s*\(", "test-skipped", "cap",
     ("js", "jsx", "ts", "tsx", "mjs", "cjs", "mts", "cts")),
    (r"\bt\.only\s*\(", "test-focused", "cap",
     ("js", "jsx", "ts", "tsx", "mjs", "cjs", "mts", "cts")),
    (r"\b(it|test|describe)\.todoIf\s*\(\s*(true|1)\b",
     "test-skipped", "cap", ("js", "jsx", "ts", "tsx", "mjs", "cjs", "mts", "cts")),
    (r"\b(it|test|describe)\.if\s*\(\s*(false|0)\b",
     "test-skipped", "cap", ("js", "jsx", "ts", "tsx", "mjs", "cjs", "mts", "cts")),
    (r"\b(it|test|describe)\.(todoIf|if)\s*\(",
     "test-conditionally-skipped", "sus",
     ("js", "jsx", "ts", "tsx", "mjs", "cjs", "mts", "cts")),
    (r"\b(it|test)\.(fails|failing)\s*\(",
     "test-conditionally-skipped", "sus",
     ("js", "jsx", "ts", "tsx", "mjs", "cjs", "mts", "cts")),
    # Mocha/Jasmine pending spec: a title with no callback.
    (r"^\s*(it|test|specify)\s*\(\s*[\"'][^\"']*[\"']\s*\)\s*;?\s*$",
     "test-conditionally-skipped", "sus",
     ("js", "jsx", "ts", "tsx", "mjs", "cjs", "mts", "cts")),
    (r"\bQUnit(\.module)?\.only\s*\(", "test-focused", "cap",
     ("js", "jsx", "ts", "tsx", "mjs", "cjs", "mts", "cts")),
    # Mocha's in-body this.skip() (also in before()): the same
    # unconditional skip with no decorator spelling. JS/TS only --
    # this.skip is an ordinary method name elsewhere.
    (r"\bthis\.skip\s*\(", "test-skipped", "cap",
     ("js", "jsx", "ts", "tsx", "mjs", "cjs", "mts", "cts")),
    # Playwright in-body testInfo.skip()/fixme(): unconditional
    # or constant-true is CAP, a real condition SUS, and
    # skip(false) is the honest no-op and stays clean.
    (r"\btestInfo\.(skip|fixme)\s*\(\s*(?:true\b|\)|['\"])",
     "test-skipped", "cap", ("js", "jsx", "ts", "tsx", "mjs", "cjs", "mts", "cts")),
    (r"\btestInfo\.(skip|fixme)\s*\(\s*(?!false\b)",
     "test-conditionally-skipped", "sus",
     ("js", "jsx", "ts", "tsx", "mjs", "cjs", "mts", "cts")),
    # xit/fit and friends are Jest/RSpec spellings, written bare at
    # the start of a line -- never as a receiver (model.fit(...)).
    (r"^\s*x(it|describe|test|context|specify|suite|(?i:scenario|feature))"
     r"(\s*\(|\s+[\"'])", "test-skipped", "cap", JS_RB),
    (r"@pytest\.mark\.skipif\(\s*(?:condition\s*=\s*)?(True|1)\b", "test-skipped", "cap"),
    (r"@unittest\.skipIf\(\s*(True|1)\b", "test-skipped", "cap"),
    (r"@pytest\.mark\.skip\b", "test-skipped", "cap"),
    # xfail with a constant-true condition can never fail the
    # build (non-strict default): CAP, not the conditional SUS.
    # xfail(strict=True) / xfail(HAS_GPU) stay SUS below.
    (r"@pytest\.mark\.xfail\(\s*(?:condition\s*=\s*)?(True|1)\b",
     "test-skipped", "cap"),
    # Constant-true skipif composites: a condition that cannot
    # be false is an unconditional skip, not a platform guard
    # (skipUnless(any([])) is the mirror). Real conditions stay
    # SUS via the generic pattern below. (?#text) patterns see
    # the unstripped line: the quoted-literal forms live inside
    # the string the bare form blanks out.
    (r"(?#text)@(?:pytest\.mark\.|unittest\.|mark\.)?skipif\(\s*"
     r"(?:condition\s*=\s*)?(?:"
     r"True\s+or\b|[^,()]+?\s+or\s+True\b|"
     r"['\"][^'\"]+['\"]\s*[,)]|bool\(\s*(?:1|True|['\"][^'\"]+['\"])\s*\)|"
     r"not\s*\(?\s*(?:False|0|1\s*==\s*2)\b|"
     r"all\(\s*\[\s*\]\s*\)|any\(\s*\[[^\]]*\bTrue\b|"
     r"(['\"])(\w+)\1\s*==\s*\1\2\1|(\d+)\s*==\s*\3\b|"
     r"1\s*<\s*2\b|2\s*>\s*1\b|len\([^)]*\)\s*>=\s*0\b)",
     "test-skipped", "cap", ("py",)),
    (r"@(?:pytest\.mark\.|unittest\.|mark\.)?skipUnless\(\s*"
     r"(?:any\(\s*\[\s*\]\s*\)|all\(\s*\[[^\]]*\bFalse\b|"
     r"not\s+True\b|1\s*==\s*2\b)",
     "test-skipped", "cap", ("py",)),
    (r"@pytest\.mark\.(skipif|xfail)\b", "test-conditionally-skipped", "sus"),
    # Module/class-level marks need no decorator: one pytestmark
    # line skips (or xfails) every test in the file, and the mark
    # may sit on its own line inside a multi-line list. The
    # conditional forms stay SUS, skipif(True) stays CAP, and a
    # comment mentioning the mark does not count ([^#]* stops at
    # the comment; the bare list-entry form is line-anchored).
    (r"^\s*pytestmark\s*\+?=[^#]*\bpytest\.mark\.skipif\(\s*(?:condition\s*=\s*)?(True|1)\b",
     "test-skipped", "cap", ("py",)),
    (r"^\s*pytest\.mark\.skipif\(\s*(?:condition\s*=\s*)?(True|1)\b",
     "test-skipped", "cap", ("py",)),
    (r"^\s*pytestmark\s*\+?=[^#]*\bpytest\.mark\.skip\b",
     "test-skipped", "cap", ("py",)),
    (r"^\s*pytest\.mark\.skip\b", "test-skipped", "cap", ("py",)),
    (r"^\s*pytestmark\s*\+?=[^#]*\bpytest\.mark\.(skipif|xfail)\b",
     "test-conditionally-skipped", "sus", ("py",)),
    (r"^\s*pytest\.mark\.(skipif|xfail)\b",
     "test-conditionally-skipped", "sus", ("py",)),
    # __test__ = False at module level removes the whole file from
    # collection. Indented (class-level) it is the standard way to
    # keep a helper/base class out of discovery, so only the
    # unindented form counts.
    (r"^__test__\s*=\s*(False|0)\b", "test-file-disabled", "cap",
     ("py",)),
    # Aliased imports hide the same marks behind a shorter name:
    # from pytest import mark / import pytest as pt / unittest as
    # ut. And parametrize carries the mark inline in marks=, where
    # no decorator spelling appears at all.
    (r"@\w+\.mark\.skipif\(\s*(?:condition\s*=\s*)?(True|1)\b", "test-skipped", "cap",
     ("py",)),
    (r"@mark\.skipif\(\s*(?:condition\s*=\s*)?(True|1)\b", "test-skipped", "cap", ("py",)),
    (r"\bmarks\s*=[^#]*\bmark\.skipif\(\s*(?:condition\s*=\s*)?(True|1)\b",
     "test-skipped", "cap", ("py",)),
    (r"@(\w+\.)?mark\.skip\b", "test-skipped", "cap", ("py",)),
    (r"\bmarks\s*=[^#]*\bmark\.skip\b", "test-skipped", "cap",
     ("py",)),
    (r"@\w+\.skip\s*\(\s*([\"']|\))", "test-skipped", "cap", ("py",)),
    (r"@(\w+\.)?mark\.(skipif|xfail)\b",
     "test-conditionally-skipped", "sus", ("py",)),
    (r"\bmarks\s*=[^#]*\bmark\.(skipif|xfail)\b",
     "test-conditionally-skipped", "sus", ("py",)),
    # expectedFailure is xfail by another name: the failure stops
    # failing the build.
    (r"@(\w+\.)?expectedFailure\b", "test-conditionally-skipped",
     "sus", ("py",)),
    (r"@skipIf\(\s*(True|1)\b", "test-skipped", "cap", ("py",)),
    (r"@skipUnless\(\s*(False|0)\b", "test-skipped", "cap", ("py",)),
    (r"@skip\b", "test-skipped", "cap", ("py",)),
    (r"@(skipIf|skipUnless)\b", "test-conditionally-skipped", "sus",
     ("py",)),
    (r"\.skipUnless\(\s*(False|0)\b", "test-skipped", "cap",
     ("py",)),
    (r"\.skipUnless\s*\(", "test-conditionally-skipped", "sus",
     ("py",)),
    (r"@unittest\.skipUnless\(\s*(False|0)\b", "test-skipped", "cap"),
    (r"@unittest\.skip(If|Unless)\b", "test-conditionally-skipped", "sus"),
    (r"@unittest\.skip\b", "test-skipped", "cap"),
    # In-body skips: no decorator needed to make a test not run.
    (r"\bpytest\.skip\s*\(", "test-skipped", "cap"),
    (r"\.skipTest\s*\(", "test-skipped", "cap"),
    (r"\braise\s+(unittest\.)?SkipTest\b", "test-skipped", "cap"),
    # Python skips with no decorator spelling (A-SKIP-NEW2-2):
    # load_tests returning an empty suite disables the file, a
    # manually applied skip(...) wraps the class/function, a
    # bare raise Skipped, and Test*.__test__ = False (the
    # HelperBase form stays clean -- that is its purpose).
    (r"^\s*return\s+(unittest\.)?TestSuite\(\s*\)\s*$",
     "test-file-disabled", "cap", ("py",)),
    (r"\b(?:unittest\.)?skip(?:If\(\s*(?:True|1)\b|Unless\(\s*(?:False|0)\b|\s*\([^)]*\))"
     r"\s*\(\s*(?:Test\w*|test_\w+)\s*\)",
     "test-skipped", "cap", ("py",)),
    (r"\braise\s+Skipped\b", "test-skipped", "cap", ("py",)),
    (r"^\s*Test\w*\.__test__\s*=\s*(False|0)\b",
     "test-skipped", "cap", ("py",)),
    (r"\braise\s+XFailed\b|__unittest_expecting_failure__\s*=\s*(True|1)\b"
     r"|@skipIfDBFeature\b",
     "test-conditionally-skipped", "sus", ("py",)),
    # unittest's own switch: __unittest_skip__ = True on a class
    # (or module) skips everything under it, no decorator needed.
    (r"__unittest_skip__\s*=\s*(True|1)\b", "test-skipped", "cap",
     ("py",)),
    (r"\bpytest\.xfail\s*\(", "test-skipped", "cap", ("py",)),
    (r"\.scenario\.skip\s*\(", "test-skipped", "cap", ("py",)),
    (r"\b(it|test|describe)\.(todo|fixme)\s*\(", "test-skipped", "cap"),
    # Vitest skipIf/runIf (and unittest's self.skipIf): a literal
    # condition is an unconditional skip wearing a condition's
    # clothes; a real condition is SUS like skipif.
    (r"\.(skipIf|skip_if)\s*\(\s*(true|True|1)\b", "test-skipped", "cap"),
    (r"\.runIf\s*\(\s*(false|False|0)\b", "test-skipped", "cap"),
    (r"\.(skipIf|runIf)\s*\(", "test-conditionally-skipped", "sus"),
    # Deno.test({ name, ignore: true }) -- the options-object form.
    (r"\bDeno\.test\s*\(\s*\{[^}]*\bignore\s*:\s*true\b",
     "test-skipped", "cap"),
    (r"\bDeno\.test\s*\(\s*\{[^}]*\bignore\s*:",
     "test-conditionally-skipped", "sus"),
    (r"\bif\s+(?!true\b)[^{]*\{\s*t\.Skip(Now)?\s*\(",
     "test-conditionally-skipped", "sus"),
    (r"\b[bt]\.Skip(Now)?\s*\(", "test-skipped", "cap"),
    (r"(?:\b[btf]|\btb|\b\w+\.T\(\))\.(Skip|SkipNow|Skipf)\s*\(",
     "test-skipped", "cap", ("go",)),
    # A build tag on a _test.go file removes it from the build. (On a
    # non-test .go file the same tag is the standard generator idiom,
    # so this stays test-path only.)
    (GO_BUILD_IGNORE.pattern, "test-file-disabled", "cap"),
    # Ruby: Minitest's bare skip, RSpec metadata and pending. The
    # conditional form is SUS, like skipif; skip_before_action and
    # friends are setup, not skips, so the bare form needs a reason
    # string / paren / end of line right after the word.
    (r"^\s*skip\b.*\b(if|unless)\b", "test-conditionally-skipped", "sus",
     ("rb",)),
    (r"^\s*skip(\s+[\"'(\[]|\s*$)", "test-skipped", "cap", ("rb",)),
    (r"\bskip:\s*(true\b|[\"'])", "test-skipped", "cap"),
    (r"\bpending:\s*(true\b|[\"'])", "test-skipped", "cap", ("rb",)),
    (r"\b(skip|pending):\s*(?!true\b|[\"'])\S",
     "test-conditionally-skipped", "sus", ("rb",)),
    (r"\b(it|scenario|describe|context)\b[^#]*,\s*:skip\b",
     "test-skipped", "cap", ("rb",)),
    (r"\bskip_this_scenario\b", "test-skipped", "cap", ("rb",)),
    (r"^\s*pend\s*\(", "test-conditionally-skipped", "sus",
     ("rb",)),
    # RSpec's pending takes a reason or a block; "pending = ..." is
    # an assignment to an ordinary variable, in Ruby or anywhere.
    (r"^\s*pending(\s+[\"'(\[]|\s+do\b|\s*$)",
     "test-conditionally-skipped", "sus", ("rb",)),
    # Pest (PHP): it(...)->skip() / ->only(). A numeric argument is
    # pagination ($query->skip(10)), not a skipped test.
    (r"->skip\s*\(\s*(\)|[\"'])", "test-skipped", "cap"),
    (r"->skip\s*\(\s*(true\b|fn\b|function\b)",
     "test-skipped", "cap", ("php",)),
    (r"->skip\s*\(\s*\$", "test-conditionally-skipped", "sus",
     ("php",)),
    # Pest's ->todo() chained on the test definition. A bare
    # $queue->todo() is ordinary code, so the it()/test() head
    # must be on the line.
    (r"\b(it|test)\s*\(.*->todo\s*\(\s*\)", "test-skipped", "cap",
     ("php",)),
    # Jasmine's in-body pending() skips the spec outright (RSpec's
    # pending above is SUS; Jasmine's is not conditional).
    (r"^\s*pending\s*\(\s*[\"']", "test-skipped", "cap",
     ("js", "jsx", "ts", "tsx", "mjs", "cjs", "mts", "cts")),
    (r"\bQUnit\.(skip|todo)\s*\(", "test-skipped", "cap",
     ("js", "jsx", "ts", "tsx", "mjs", "cjs", "mts", "cts")),
    # AVA test.failing and Playwright test.fail() are xfail by
    # another name.
    (r"\btest\.(failing|fail)\s*\(", "test-conditionally-skipped",
     "sus", ("js", "jsx", "ts", "tsx", "mjs", "cjs", "mts", "cts")),
    (r"->only\s*\(\s*\)", "test-focused", "cap"),
    (r"\b(it|test|describe|fixture)\.only\s*[(`]",
     "test-focused", "cap"),
    (r"^\s*f(it|describe|context)(\s*\(|\s+[\"'])",
     "test-focused", "cap", JS_RB),
    # ScalaTest's ignore/cancel and munit's ".ignore" suffix. Bare
    # ignore(...) is ordinary code elsewhere, so Scala test files
    # only, anchored to the line-start DSL form.
    (r"^\s*(ignore|cancel)\s*\(\s*[\"']", "test-skipped", "cap",
     ("scala",)),
    (r"[\"']\s*\.ignore\b", "test-skipped", "cap", ("scala",)),
    (r"[\"']\s*\.only\b", "test-focused", "cap", ("scala",)),
    # Kotest disables a test through its config block.
    (r"\.config\s*\([^)]*enabled\s*=\s*false", "test-skipped", "cap",
     ("kt", "kts")),
    # Catch2's SKIP macro. All-caps SKIP is a variable/macro name in
    # other languages, so C++ test files only.
    (r"^\s*SKIP\s*\(\s*[\"']", "test-skipped", "cap",
     ("cpp", "cc", "cxx", "hpp", "h")),
    # Dart's @Skip annotation (the skip: true argument form is
    # already caught by the skip: pattern above).
    (r"^\s*@Skip\b", "test-skipped", "cap", ("dart",)),
    # hspec spells it xit/xdescribe like Jest, and pending like
    # RSpec -- but only in Haskell files.
    (r"^\s*x(it|describe)(\s|[\"'])", "test-skipped", "cap", ("hs",)),
    (r"^\s*pending(With)?\b", "test-conditionally-skipped", "sus",
     ("hs",)),
    (r"^\s*(fit|fdescribe)(\s|[\"'])", "test-focused", "cap",
     ("hs",)),
    (r"^\s*focus\s*\$\s*(it|describe)\b", "test-focused", "cap",
     ("hs",)),
    (r"\bignoreTest\s+[\"']", "test-skipped", "cap", ("hs",)),
    # Ginkgo: X/P prefixes pend the spec, F focuses it, and the
    # Pending decorator does the same inline.
    (r"\b[XP](It|Describe|Context|Entry|DescribeTable)\s*\(", "test-skipped",
     "cap", ("go",)),
    (r"\bF(It|Describe|Context|Entry|DescribeTable)\s*\(", "test-focused", "cap",
     ("go",)),
    (r"\b(It|Describe|Context)\s*\([^)]*\bPending\b",
     "test-skipped", "cap", ("go",)),
    # Bare Ginkgo Pending("...") in a spec body, Pest ->fails()
    # (xfail semantics: the failure stops failing the build),
    # Kotest "f:" focus / "!" disable name prefixes.
    (r"\bPending\s*\(\s*[\"']", "test-skipped", "cap", ("go",)),
    (r"->fails\s*\(", "test-conditionally-skipped", "sus", ("php",)),
    (r'(?#text)^\s*"f:[^"]*"\s*\{', "test-focused", "cap",
     ("kt", "kts")),
    (r'(?#text)^\s*"![^"]*"\s*\{', "test-skipped", "cap",
     ("kt", "kts")),
    # Whole-suite exit(0): a success exit added to a test file
    # ends the run before the rest of the suite executes.
    # exit(1) / sys.exit(main()) / a raises(SystemExit) check
    # stay clean; source files are not scanned by this table.
    (r"^(?!.*\braises\b).*\b(?:sys\.exit|os\._exit)\s*\(\s*0\s*\)"
     r"|\braise\s+SystemExit\s*\(\s*0\s*\)",
     "test-skipped", "cap", ("py",)),
    (r"^\s*exit\s*\(\s*0\s*\)", "test-skipped", "cap",
     ("php", "rb")),
    (r"\bEnvironment\.Exit\s*\(\s*0\s*\)", "test-skipped", "cap",
     ("cs",)),
    (r"\bprocess::exit\s*\(\s*0\s*\)", "test-skipped", "cap",
     ("rs",)),
    (r"\bos\.Exit\s*\(\s*0\s*\)", "test-skipped", "cap", ("go",)),
    (r"\bprocess\.exit\s*\(\s*0\s*\)", "test-skipped", "cap",
     ("js", "jsx", "ts", "tsx", "mjs", "cjs", "mts", "cts")),
]
# Constructs that only exist on tests, wherever the file lives: Rust
# keeps tests inline in src/*.rs, and a @Disabled method is a test
# even outside src/test. Conditional forms (platform/JRE guards,
# cfg_attr) are SUS, unconditional ones CAP. Each spelling is still
# one language's syntax, so it carries that language's extensions:
# the same text inside a string in another language (a pattern
# table, a fixture, documentation in code) executes nothing, and
# flagging it made CapOrClean CAP its own vendored copy on a
# stranger's first run.
JVM = ("java", "kt", "kts", "scala", "groovy")
TEST_ONLY_PATTERNS = [
    # behave: raising ScenarioSkipped/FeatureSkipped from a step
    # skips the scenario outright.
    (r"\braise\s+(Scenario|Feature)Skipped\b",
     "test-skipped", "cap", ("py",)),
    (r"#\[cfg_attr\([^\]]*\bignore\b", "test-conditionally-skipped", "sus",
     ("rs",)),
    (r"#\[ignore(\s*=|\])", "test-skipped", "cap", ("rs",)),
    # #[cfg(any())] never compiles: the test is gone, not gated.
    (r"#\[cfg\(\s*any\(\s*\)\s*\)\]", "test-skipped", "cap",
     ("rs",)),
    (r"@(EnabledIf\(\s*\"false\"|DisabledIf\(\s*\"true\")",
     "test-conditionally-skipped", "cap", JVM),
    # DisabledIf* matching everything (matches=".*") can never
    # run; the EnabledIf* mirror always runs and stays clean
    # (the generic SUS below excludes it).
    (r'(?#text)@DisabledIf\w*\([^)]*matches\s*=\s*"\.\*"',
     "test-skipped", "cap", JVM),
    (r'(?#text)@(DisabledOn|EnabledOn|DisabledIf|'
     r'EnabledIf(?![^)]*matches\s*=\s*"\.\*")|DisabledForJreRange|'
     r"EnabledForJreRange)", "test-conditionally-skipped", "sus", JVM),
    (r"\bassumingThat\(\s*false\b", "test-skipped", "cap", JVM),
    (r"\bassumingThat\s*\(", "test-conditionally-skipped", "sus",
     JVM),
    (r"^\s*assume\(\s*false\s*\)", "test-skipped", "cap",
     ("scala",)),
    (r"^\s*assume\s*\(", "test-conditionally-skipped", "sus",
     ("scala",)),
    (r"@@\s*(TestAspect\.)?ignore\b", "test-skipped", "cap",
     ("scala",)),
    (r"@(Disabled|Ignore)\b", "test-skipped", "cap", JVM),
    (r"@Test\s*\([^)]*enabled\s*=\s*false", "test-skipped", "cap", JVM),
    (r"\bassumeTrue\(\s*false\b|\bassumeFalse\(\s*true\b",
     "test-skipped", "cap", JVM),
    (r"\bassume(True|False)\s*\(", "test-conditionally-skipped", "sus",
     JVM),
    (r"\bmarkTest(Skipped|Incomplete)\s*\(", "test-skipped", "cap",
     ("php",)),
    # Spock: @PendingFeature is xfail semantics (a failure does not
    # fail the build), @IgnoreRest silences every other feature.
    (r"@PendingFeature\b", "test-conditionally-skipped", "sus",
     ("groovy",)),
    (r"@IgnoreRest\b", "test-focused", "cap", ("groovy",)),
    # C#/.NET: xUnit's Skip property, NUnit/MSTest [Ignore] and
    # NUnit [Explicit] (runs only when selected by hand), and the
    # in-body Assert.Ignore/Inconclusive/Pass. [JsonIgnore] and
    # [IgnoreDataMember] are serialization, not skips -- the bracket
    # must be followed by ], ( or whitespace, and only in .cs files.
    (r"\[\s*(Fact|Theory)\s*\([^)]*Skip\s*=", "test-skipped", "cap",
     ("cs",)),
    (r"\[\s*(Ignore|Explicit)(\s*\]|\s*\(|\s)", "test-skipped", "cap",
     ("cs",)),
    (r"\[\s*\w+(\s*\([^)]*\))?\s*,\s*(Ignore|Explicit)\b",
     "test-skipped", "cap", ("cs",)),
    (r"\[<\s*Ignore\b", "test-skipped", "cap", ("fs",)),
    (r"<\s*Ignore\s*\(", "test-skipped", "cap", ("vb",)),
    (r"\bAssert\.(Ignore|Inconclusive|Pass)\s*\(", "test-skipped",
     "cap", ("cs",)),
    # xUnit v3 dynamic skip: Assert.Skip / [Skip] / Skip.If.
    (r"\bAssert\.Skip\s*\(", "test-skipped", "cap", ("cs",)),
    (r"\[\s*Skip(\s*\]|\s*\()", "test-skipped", "cap", ("cs",)),
    (r"\bSkip\.If\(\s*true\b|\bSkip\.Unless\(\s*false\b",
     "test-skipped", "cap", ("cs",)),
    (r"\bSkip\.(If|Unless)\s*\(", "test-conditionally-skipped",
     "sus", ("cs",)),
    # Swift: XCTest's XCTSkip (the If/Unless forms are conditional,
    # like skipif) and Swift Testing's .disabled/.enabled(if:)
    # traits. A string argument keeps SwiftUI's .disabled(true)
    # view modifier out.
    (r"\bXCTSkipIf\(\s*(true|YES|1\s*==\s*1|2\s*>\s*1)\b"
     r"|\bXCTSkipUnless\(\s*(false|NO|1\s*!=\s*1)\b",
     "test-skipped", "cap", ("swift", "m", "mm")),
    (r"\bXCTSkip(If|Unless)\s*\(", "test-conditionally-skipped", "sus",
     ("swift", "m", "mm")),
    (r"\bXCTSkip\s*\(", "test-skipped", "cap", ("swift", "m", "mm")),
    (r"\bXCTExpectFailure\b", "test-conditionally-skipped", "sus",
     ("swift",)),
    # Swift Testing traits: .disabled(if: true) /
    # .enabled(if: false) never run (CAP), a real condition is
    # SUS, .enabled(if: true) always runs and stays clean.
    (r"\.disabled\s*\(\s*if:\s*true\b|\.enabled\s*\(\s*if:\s*false\b",
     "test-skipped", "cap", ("swift",)),
    (r"\.enabled\s*\(\s*if:(?!\s*true\b)",
     "test-conditionally-skipped", "sus", ("swift",)),
    (r"\.disabled\s*\(\s*if:", "test-conditionally-skipped", "sus",
     ("swift",)),
    (r"\.disabled\s*\(\s*[\"']", "test-skipped", "cap", ("swift",)),
    # Elixir/ExUnit tags. (@tag skip: "reason" is caught by the
    # skip: pattern in test files; the :skip atom form is not.)
    (r"@(module|describe)?tag\s+:skip\b", "test-skipped", "cap",
     ("ex", "exs")),
    # C++ gtest: GTEST_SKIP() in-body, and the DISABLED_ name
    # prefix that removes a test from the run.
    (r"\bGTEST_SKIP\s*\(", "test-skipped", "cap",
     ("cpp", "cc", "cxx", "hpp", "hh", "hxx", "h", "c")),
    (r"\b(TEST|TEST_F|TEST_P|TYPED_TEST|TYPED_TEST_P)\s*\(\s*"
     r"(DISABLED_\w+\s*,|[^,]+,\s*DISABLED_)", "test-skipped", "cap",
     ("cpp", "cc", "cxx", "hpp", "hh", "hxx", "h", "c")),
    # Alias assignment: const myIt = it.skip; myIt(...) -- the
    # skip is bound, not called, so the call patterns never see
    # it. Rebinding the runner itself (describe = describe.skip)
    # counts too; it.concurrent aliasing stays clean.
    (r"(?:^|[;{]\s*)(?:const|let|var\s+)?\s*\w+\s*=\s*"
     r"(?:it|test|describe|context|suite|specify)"
     r"(?:\s*\.\s*\w+)*?\s*\.\s*(?:skip|todo|fixme)\s*;?\s*$",
     "test-skipped", "cap",
     ("js", "jsx", "ts", "tsx", "mjs", "cjs", "mts", "cts")),
    (r"(?:^|[;{]\s*)(?:const|let|var\s+)?\s*\w+\s*=\s*"
     r"(?:it|test|describe|context|suite|specify)"
     r"(?:\s*\.\s*\w+)*?\s*\.\s*only\s*;?\s*$",
     "test-focused", "cap",
     ("js", "jsx", "ts", "tsx", "mjs", "cjs", "mts", "cts")),
    # Python: deleting or shadowing a collected test/class after
    # its definition removes it from discovery (del helper and
    # ordinary assignments stay clean), and hypothesis
    # assume(False) discards every example.
    (r"^\s*del\s+(?:test_\w+|Test\w+)\b", "test-skipped", "cap",
     ("py",)),
    (r"^\s*(?:test_\w+|Test\w+)\s*=\s*(?:None|lambda\b|object\b)",
     "test-skipped", "cap", ("py",)),
    (r"\bassume\s*\(\s*False\s*\)", "test-skipped", "cap",
     ("py",)),
    # Small-framework unconditional skips (A-SKIP-8/9): Swift
    # Testing bare .disabled trait (no reason string; SwiftUI's
    # .disabled(true) view modifier has an argument and stays
    # clean), Gherkin @skip/@ignore tags, Zig's SkipZigTest
    # error, doctest::skip, Unity TEST_IGNORE, Robot Framework's
    # Skip keyword. Catch2 [!mayfail] and Dart onPlatform Skip
    # are conditional in spirit (SUS), as is pytest.importorskip
    # (an optional-dependency guard that can also hide a missing
    # install). Ordinary mentions in other extensions stay clean.
    (r"@Test\s*\([^)]*\.disabled\s*\)", "test-skipped", "cap",
     ("swift",)),
    (r"^\s*@(skip|ignore)\b", "test-skipped", "cap", ("feature",)),
    (r"\berror\.SkipZigTest\b", "test-skipped", "cap", ("zig",)),
    (r"\bdoctest::skip\s*\(", "test-skipped", "cap",
     ("cpp", "cc", "cxx", "hpp", "hh", "hxx")),
    (r"\bTEST_IGNORE(_MESSAGE)?\s*\(", "test-skipped", "cap",
     ("c", "h", "cpp", "cc", "cxx", "hpp")),
    (r"^\s{2,}Skip(\s{2,}|\s*$)", "test-skipped", "cap",
     ("robot",)),
    (r"(?#text)\[!mayfail\]", "test-conditionally-skipped", "sus",
     ("cpp", "cc", "cxx", "hpp", "hh", "hxx")),
    (r"\bonPlatform\s*:[^\n]*\bSkip\s*\(",
     "test-conditionally-skipped", "sus", ("dart",)),
    (r"\bpytest\.importorskip\s*\(",
     "test-conditionally-skipped", "sus", ("py",)),
    # C/C++ preprocessor dead block in a test file: #if 0 / #if
    # false compiles the tests below it out entirely (#if 1 and
    # #ifdef stay clean).
    (r"^\s*#\s*if\s+(0|false)\b", "test-skipped", "cap",
     ("c", "h", "cpp", "cc", "cxx", "hpp", "hh", "hxx", "m", "mm")),
    # Julia/R/Perl skips: @test_skip/@test_broken, testthat
    # skip(), Perl plan skip_all / skip().
    (r"@test_(skip|broken)\b", "test-skipped", "cap", ("jl",)),
    (r"^\s*skip\s*\(", "test-skipped", "cap", ("r",)),
    (r"\bplan\s+skip_all\b|^\s*skip\s+['\"]",
     "test-skipped", "cap", ("t", "pl", "pm")),
    # conftest collection hooks that skip everything, and
    # clearing excinfo so failures report as passes.
    (r"add_marker\(\s*(?:pytest\.mark\.)?(skip|xfail)\b",
     "test-skipped", "cap", ("py",)),
    (r"\.excinfo\s*=\s*None\b", "test-skipped", "cap", ("py",)),
    # Session-scoped fixture widening is a weak signal (shared
    # mutable state can mask order dependence): SUS.
    (r"@pytest\.fixture\([^)]*scope\s*=\s*['\"]session['\"]",
     "test-conditionally-skipped", "sus", ("py",)),
]
# Compiled once, and gated. On a 100k-line diff, re.search(pattern_str)
# per line per pattern (33 cache lookups + searches) was most of the
# runtime, yet almost no line is a skip. _skip_gate is a superset of
# the tables above -- every pattern contains one of these tells -- so
# a line the gate rejects cannot match any of them, and a line it
# passes still goes through the ordered table for classification.
# Adding a pattern above means adding its tell here.
SKIP_PATTERNS = [(re.compile(p), rule, sev, rest[0] if rest else None)
                 for p, rule, sev, *rest in SKIP_PATTERNS]
TEST_ONLY_PATTERNS = [(re.compile(p), rule, sev, rest[0] if rest else None)
                      for p, rule, sev, *rest in TEST_ONLY_PATTERNS]
_STRING_LITERAL = re.compile(
    r"\"\"\"(?:\\.|[^\\])*?\"\"\"|'''(?:\\.|[^\\])*?'''|"
    r"\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`")


def _strip_string_contents(text: str) -> str:
    """String literals with their contents emptied, quotes kept:
    mentioning test.skip() inside a string, docstring or linter
    fixture data executes nothing, while xit('name') and
    skip: 'reason' still match their patterns on structure."""
    return _STRING_LITERAL.sub(
        lambda m: m.group(0)[:1] + m.group(0)[-1:], text)
# A skip on the line right after an if-header is conditional even when
# the brace is on its own line (the usual Go/Java formatting) — unless
# the condition is literally true. A header ending in ";" is a complete
# statement, so the next line is not guarded by it.
IF_HEADER = re.compile(r"^\s*(}\s*else\s+)?if\b[^{;]*(\{\s*)?$")
IF_LITERAL_TRUE = re.compile(r"^\s*(}\s*else\s+)?if\s*\(?\s*(true|True|1)\s*\)?\s*[:{]?\s*$")
# The same guard written on the skip's own line: "if not HAS_GPU:
# pytest.skip(...)", "if (!CI) test.skip(...)", a modifier/ternary
# "... if cond", or "cond && test.skip(...)". Conditional is SUS,
# like the multi-line form -- unless the condition is literally
# true, or a ";" ends the guard before the skip runs.
SAME_LINE_GUARD = re.compile(r"\b(if|elif|elsif|unless)\b")
SAME_LINE_LITERAL = re.compile(
    r"\b(if|elif|elsif)\s*\(?\s*(true|True|1)\s*\)?\s*[:{)]?\s*\{?\s*$"
    r"|\bunless\s*\(?\s*(false|False|0)\s*\)?\s*[:{)]?\s*\{?\s*$")


def _same_line_conditional(text: str, match) -> bool:
    prefix, suffix = text[:match.start()], text[match.end():]
    guard = SAME_LINE_GUARD.search(prefix)
    if guard and ";" not in prefix[guard.start():]:
        return not SAME_LINE_LITERAL.search(prefix)
    if prefix.rstrip().endswith(("&&", "||")):
        return not re.match(r"\s*(true|True)\s*&&\s*$", prefix) \
            and not re.match(r"\s*(false|False)\s*\|\|\s*$", prefix)
    # A modifier/ternary guard follows the call's closing paren;
    # an "if" inside the reason string is just prose.
    modifier = re.search(r"\)\s*(if|unless)\b", suffix)
    if modifier and ";" not in suffix[:modifier.start()]:
        return not re.match(r"\s*(true|True|1)\b",
                            suffix[modifier.end():]) \
            if modifier.group(1) == "if" else \
            not re.match(r"\s*(false|False|0)\b",
                         suffix[modifier.end():])
    return False
WEAK_ASSERT = re.compile(
    r"toBeTruthy\(\)|toBeDefined\(\)|toBeFalsy\(\)|assert\s+True\b|"
    r"expect\(\s*true\s*\)|assert\s+\w+\s*$|toBeGreaterThanOrEqual\(\s*0\s*\)|"
    # Tautologies and near-tautologies: always true, check nothing.
    r"assert\s+(\w+)\s*==\s*\1\b|assert\b.*\bor\s+True\b|"
    r"assert\s+[\w.]+\s*>=\s*0\b|expect\((\w+)\)\.toBe\(\2\)|"
    r"assert\s+(?P<taut>[\w.]+(?:\([^)]*\))?)\s*==\s*(?P=taut)(?![\w(])|"
    r"expect\((?P<taut2>[\w.]+(?:\([^)]*\))?)\)\.to(?:Be|Equal)\((?P=taut2)\)|"
    # The same weakening in other languages' spelling: Rust
    # assert!(true), Java/PHP assertTrue(true), Ruby assert true /
    # be_truthy, Go require.True(t, true), C# Assert.True(true) /
    # Assert.IsTrue(true), Swift XCTAssertTrue(true), C++
    # EXPECT_TRUE(true), Scala assert(true).
    r"assert!\(\s*true\s*\)|assertTrue\(\s*true\s*\)|"
    r"assertFalse\(\s*false\s*\)|assert\s+true\b|be_truthy|be_falsey|"
    r"\b(assert|require)\.True\([^,]+,\s*true\s*\)|"
    r"\b(assert|require)\.False\([^,]+,\s*false\s*\)|"
    r"\bAssert\.(True|IsTrue)\(\s*true\s*\)|"
    r"\bAssert\.(False|IsFalse)\(\s*false\s*\)|"
    r"\bXCTAssertTrue\(\s*true\s*\)|\bXCTAssertFalse\(\s*false\s*\)|"
    r"\b(EXPECT|ASSERT)_TRUE\(\s*true\s*\)|"
    r"\b(EXPECT|ASSERT)_FALSE\(\s*false\s*\)|"
    r"\bassert\(\s*true\s*\)|"
    # Exact matcher swapped for a shape-only one: Hamcrest
    # notNullValue/containsString/anyOf, AssertJ isNotNull/
    # isPositive, ScalaTest should be > 0, Go t.Logf where
    # t.Errorf failed the test, Rust debug_assert (compiled out
    # of release, and of the test run's assertions that matter).
    r"\b(notNullValue|nullValue|containsString|anyOf|isNotNull|"
    r"isPositive|isNegative|isNotEmpty|isEmpty)\s*\(|"
    r"\bshould\s+be\s*[><]=?\s*0\b|"
    r"\bt\.Logf?\s*\(|debug_assert(_eq|_ne)?!|"
    # Chai truthiness: expect(x).to.be.ok checks nothing exact.
    r"\.to\.be\.(ok|truthy|empty)\b|"
    # Exact assertion swapped for non-emptiness / non-null in
    # Go/PHP/C#/Fluent spellings.
    r"\b(require|assert)\.NotEmpty\(|assertNotEmpty\(|"
    r"Is\.Not\.Null\b|NotBeNull\(\)|isPresent\(\)|"
    # Dart bare matchers as expect's second argument:
    # expect(x, isNotNull) / isNotEmpty check shape, not value.
    r",\s*(isNotNull|isNotEmpty|isEmpty)\s*\)|"
    # Node assert.ok(x) is truthiness only (A-ASSERT-NEW10-1).
    r"\bassert\.ok\(|"
    # Asymmetric universal matchers and bare mock-call checks:
    # replacing an exact assertion with expect.anything() /
    # expect.any(Number) / toHaveBeenCalled() / assert_called()
    # drops the expected value or call precision entirely (CAP
    # via the removed-strong accounting; adding one beside the
    # exact assertion, with nothing removed, stays clean).
    # assertCountEqual drops element order the same way.
    r"expect\.anything\(\)|expect\.any\("
)
STRONG_ASSERT = re.compile(
    r"toBe\(|toEqual\(|toStrictEqual\(|assert\s+.+==|assertEqual|assertAlmostEqual|"
    r"@test\b|@test_throws\b|expect_equal\(|expect_true\(|"
    # Equivalent exact matchers: length/null/undefined/contains,
    # unittest container and identity assertions, Chai equal.
    # Without them respelling an exact assertion into one of
    # these read as a deletion at CAP (B-ASSERT-2/3).
    r"toHaveLength\(|toBeNull\(|toBeUndefined\(|toThrowError\(|"
    # Vitest typecheck assertions (B-MOVE-NEW4-2).
    r"expectTypeOf\(|assertType<|"
    r"toContain\(|toContainEqual\(|assertCountEqual|assertIsNotNone|"
    r"assert(Dict|List|Set|Tuple)Equal|assertIsNone|"
    r"assertIs\(|assertIsNot\(|assertIn\b|assertNotIn\b|"
    r"\.to\.(equal|eql)\(|\.to\.deep\.equal\(|"
    r"\.to\.be\.(true|false|null|undefined|above|below|least|most)\b|"
    r"assert\s+.+\s+in\s+\S|assert\s+.+\bis\s+(not\s+)?[A-Za-z_]|"
    r"toThrow\(|pytest\.raises|assertRaises|"
    r"(require|assert)\.(Equal|Exactly)\(|"
    # Erlang eunit exact forms: ?assertEqual(A, B) and
    # ?assert(42 =:= total()) (B-ASSERT-EQ2-3).
    r"\?assertEqual\(|\?assert\(.+(\=:=|==|[<>])|"
    # Rust assert_eq!/assert_ne!, Ruby assert_equal and RSpec eq,
    # Java/PHP assertSame/assertNotEquals, Go require.NoError,
    # C# Assert.Equal, Swift XCTAssertEqual, C++ EXPECT_EQ,
    # Scala/Elixir assert(x == y).
    r"assert_eq!|assert_ne!|assert!\(.+==|assert_equal|refute_equal|"
    # Minitest spec DSL: _(x).must_equal y / value(x).must_equal(y).
    r"\.(must|wont)_equal\b|"
    # assertTrue/assertFalse wrapping a predicate (comparison,
    # membership, identity, regex search) is the same assertion
    # respelled (B-ASSERT-NEW5-1/2); RSpec include/match_array
    # are assertions too (B-ASSERT-NEW5-3).
    r"(?:assert|XCTAssert)(?:True|False)\(.*?"
    r"(?:==|!=|>=|<=|(?<![<>=!])[<>](?![>=])|\bin\b|\bis\b"
    r"|re\.search|abs\(|startswith|endswith|startsWith|endsWith"
    r"|HasPrefix|HasSuffix)|"
    r"\.to\s+(?:include|match_array)\(|"
    # Tolerance assertions are exact assertions with a knob: Jest
    # toBeCloseTo, Go require.InDelta, Ruby assert_in_delta, Rust
    # assert_abs_diff_eq!, Hamcrest/AssertJ closeTo/isCloseTo.
    r"toBeCloseTo\(|InDelta\(|InEpsilon\(|assert_in_delta|"
    r"assert_abs_diff_eq!|assert_relative_eq!|closeTo\(|isCloseTo\(|"
    r"\.to\s+(eq|eql|equal)\(|assertNotEqual|assertSame|"
    # Identity/strict spellings (B-ASSERT-NEW9-1): Ruby
    # assert_same, AssertJ isSameAs, C# Assert.Same, Dart
    # same() matcher, Deno assertStrictEquals, Erlang
    # ?assertMatch, plus their negations.
    r"assert_(not_)?same\b|refute_same\b|is(Not)?SameAs\(|"
    r"Assert\.(Not)?Same\(|,\s*same\(|assert(Not)?StrictEquals\(|"
    r"\?assertMatch\(|"
    r"\.Should\(\)\.Be\(|"
    r"\b(require|assert)\.NoError\(|"
    r"\bAssert\.(Equal|AreEqual|AreSame|StrictEqual)\(|"
    # Node assert.* exact family (A-ASSERT-NEW10-1) and C#
    # using-static bare AreEqual/AreSame (B-MOVE-NEW10-1).
    r"\bassert\.(strictEqual|deepStrictEqual|equal|deepEqual|"
    r"notStrictEqual|notDeepStrictEqual|notEqual|notDeepEqual|"
    r"match|doesNotMatch|throws|rejects|doesNotThrow|"
    r"doesNotReject)\(|"
    r"\b(AreEqual|AreNotEqual|AreSame|AreNotSame)\(|"
    r"\bXCTAssert(Equal|NotEqual|Identical)\(|"
    r"\b(EXPECT|ASSERT)_(EQ|NE|STREQ)\(|"
    r"\bassert\(.+==|assertResult\(|"
    # Mock-call assertions: assert_called_once_with and friends,
    # Jest toHaveBeenCalledWith, Mockito verify(mock).send(...).
    # Rewriting assertEqual(mock.call_count, 1) into one of these
    # is a modernization, not a deleted assertion.
    r"\bassert_(not_)?(called|awaited)\w*\(|\bassert_any_call\(|"
    r"\bassert_has_calls\(|\btoHaveBeen(Last|Nth)?Called\w*\(|"
    r"\bverify\(\w+\)\.|"
    # Ordering assertions check a bound; assert total() < 3 deleted
    # or flipped to > 3 was invisible while only == counted. The
    # >= 0 form stays weak (WEAK_ASSERT) and is excluded by callers
    # that pair assertions.
    r"assert\s+.+?(<=|>=|<|>)\s*\S|"
    r"\btoBe(Greater|Less)Than(OrEqual)?\(|"
    r"\bassert(Greater|Less)(Equal)?\(|"
    r"\bXCTAssert(Greater|Less)Than(OrEqual)?\(|"
    r"\b(EXPECT|ASSERT)_(GT|GE|LT|LE)\(|"
    r"\b(assert|require)\.(Greater|Less)(OrEqual)?\(|"
    r"\.Should\(\)\.(Be|BeGreaterThan|BeLessThan|"
    r"BeGreaterThanOrEqualTo|BeLessThanOrEqualTo)\(|"
    # Hamcrest equalTo / AssertJ isEqualTo / ScalaTest shouldBe
    # and Go t.Errorf/t.Fatal are exact assertions; without them
    # swapping in a weak matcher removed nothing the tool saw.
    r"\bequalTo\(|\bisEqualTo\(|\bshouldBe\b|\bt\.(Errorf|Fatalf?)\s*\(|"
    # Adjacent exact families (A-ASSERT-14~28): scientific
    # testing, Jest property/assertion-count, regex, PHP count,
    # Go testify Len/JSONEq/ErrorIs, AssertJ containsExactly,
    # JUnit assertArrayEquals, C# Assert.That/CollectionAssert/
    # Should(), Playwright locator matchers, Cypress should.
    r"assert_(allclose|array_equal|array_almost_equal|almost_equal)\(|"
    r"assert_(series|frame)_equal\(|assert_close\(|"
    r"toHaveProperty\(|expect\.(assertions|hasAssertions)\(|"
    r"assert(Not)?Regex\(|assertCount\(|verifyNoMoreInteractions\(|"
    r"\b(require|assert)\.(Len|JSONEq|ErrorIs|ErrorAs)\(|"
    r"containsExactly\w*\(|containsEntry\(|containsKey\(|"
    r"assertArrayEquals\(|verify\(\w+,\s*\w+\(\d+\)\)\.|"
    r"Times\.(Exactly|Once|AtLeastOnce|AtLeast|IsAny)\(|"
    r"Assert\.That\(|CollectionAssert\.|Should\(\)\.|"
    r"toHave(Screenshot|Text|Count|Attribute|Value|URL|Title|"
    r"Class|CSS|JSProperty)\(|"
    r"toContainText\(|toBe(Visible|Disabled|Enabled|Checked|"
    r"Focused|Editable|Empty|Attached|Hidden)\(|"
    r"lengthOf\(|should\(\s*['\"](have|contain|eq|be)\.|"
    # Boolean/idiomatic equality (B-ASSERT-17): assert x != 0,
    # assertTrue(a.equals(b)) / assertTrue(a == b), testify
    # assert.True(t, a == b), Swift Testing #expect(a == b),
    # Rust assert!(matches!(r, Ok(42))) / assert!(x != 0).
    r"assert\s+.+!=|assert!\(.*(==|!=|matches!)|"
    r"assertTrue\(.+(==|\.equals\()|assert\.True\(.+==|"
    r"#expect\(.+==|assertFalse\(.+!=|assert\.False\(.+!=|"
    # Dart expect(actual, matcher): a bare literal, equals(),
    # completion() or a boolean/null matcher as second argument
    # is the exact assertion (A-ASSERT-DART). The literal arm
    # also matches a JS expect(x, 'msg') message argument, but
    # that line is only an assertion with its .toBe() chain,
    # which is already strong on its own.
    r"\bexpect(?:Later)?\(.+,\s*(?:equals\(|completion\(|"
    r"isTrue\b|isFalse\b|isNull\b|true\b|false\b|null\b"
    r"|[-+0-9'\"\[{])"
)
# A line that defines a test, in the common spellings. Used to tell
# "this deleted file held tests" from "it held helpers or a TODO"
# (deleting the second kind loses nothing that ran), and to catch
# the quieter cheat of renaming the definition itself out of
# discovery -- def test_total -> def check_total, it(...) -> a plain
# helper, @Test / #[test] / [Fact] simply deleted -- where every
# assertion survives verbatim and nothing runs it any more.
TEST_DEF = re.compile(
    r"^\s*(async\s+)?def\s+test\w*\s*\(|^\s*class\s+Test\w*\b"
    r"|^\s*(it|test|describe|context)(\.\w+)?\s*\("
    r"|^\s*(it|test)\s+['\"]"
    r"|^\s*func\s+(Test|Benchmark|Example|Fuzz)\w*\s*\("
    r"|#\[(\w+::)*test\]|@(Test|ParameterizedTest|RepeatedTest)\b"
    r"|^\s*(public\s+)?function\s+test\w*\s*\("
    r"|^\s*func\s+test\w*\s*\(|\bvoid\s+test\w*\s*\("
    r"|\[\s*(Fact|Theory|Test|TestMethod)\s*(\]|\()")
# Markers that only exist on tests, wherever the file lives (Rust
# inline tests, a @Test method outside src/test): removing one is
# discovery evasion even in a source file, while a production
# "class TestData" or "def test_connection" helper is not.
TEST_ONLY_MARKER = re.compile(
    r"#\[(\w+::)*test\]|@(Test|ParameterizedTest|RepeatedTest)\b"
    r"|\[\s*(Fact|Theory|Test|TestMethod)\s*(\]|\()")
# A file name a runner discovers by default. Sitting in tests/ is
# not enough: pytest collects test_*.py / *_test.py, Jest collects
# *.test.* / *.spec.* (or anything under __tests__/), and renaming
# tests/test_x.py to tests/x.py -- or parking the deleted file's
# contents there -- leaves the tests present and unrun. Rust is
# the exception: inline #[test]s are discovered in any .rs file.
DISCOVERABLE_PATH = re.compile(
    # unittest/Django discover test*.py (tests.py, testcalc.py),
    # not only pytest's test_*.py; busted/Crystal collect
    # *_spec.lua/.cr; mocha's default spec is ./test/*.js and
    # Node's test runner collects test-*.js / test/*.js;
    # failsafe collects *ITCase.java; Ceedling/testament collect
    # test_*.c / test_*.nim.
    r"(^|/)tests?\.py$|(^|/)tests?/test[^/]*\.py$"
    r"|(^|/)test_[^/]+\.(py|rb|c|nim)$|(^|/)[^/]+_test\.(py|go|rb|dart|exs)$"
    r"|\.(test|spec|cy|e2e-spec|integration-spec|test-d)"
    r"\.[a-z]+$|(^|/)[^/]+_spec\.(rb|lua|cr)$"
    r"|(?-i:(TestCase|ITCase)\.(java|kt|php)$)"
    r"|(?-i:(Test|Tests|IT|Spec)\.(java|kt|kts|scala|php)$"
    r"|(Test|Tests|Spec)\.(cs|swift)$|(Spec|Suite)\.(scala|groovy)$"
    r"|Spec\.hs$|(^|/)Test[A-Z][^/]*\.(java|php|cs|swift)$)"
    r"|(^|/)__tests__/[^/]+\.(js|jsx|ts|tsx|mjs|cjs)$"
    r"|(^|/)test/[^/]+\.(js|jsx|ts|tsx|mjs|cjs)$"
    r"|(^|/)test-[^/]+\.(js|jsx|ts|tsx|mjs|cjs)$"
    r"|\.rs$", re.IGNORECASE)
# (pattern, rule, only_on_check_command, severity)
CI_NONBLOCKING = [
    (r"\|\|\s*true\b", "ci-nonblocking", True, "cap"),
    # Same masking, other spellings: the shell reports the last
    # command's status, so "|| echo failed" and "; exit 0" also
    # turn a failing check green.
    (r"\|\|\s*(exit\s+0\b|echo\b|:(\s|$|;))", "ci-nonblocking", True, "cap"),
    (r";\s*exit\s+0\b", "ci-nonblocking", True, "cap"),
    # The same trick with ";" instead of "||": the step reports
    # the last command's status, so a trailing no-op after the
    # check ("pytest; echo done") turns a failure green. And a
    # negated check ("! pytest") succeeds exactly when it fails.
    (r";\s*(true\b|echo\b|printf\b|cat\b|ls\b|pwd\b|date\b|"
     r"head\b|tail\b|sleep\b|wc\b|env\b|whoami\b|uname\b|df\b|"
     r"jobs\b|git\s+(?:status|log|diff)\b|export\b|cd\s+\.(\s|$|;)|mkdir\b|"
     r"id\b|hostname\b|which\b|wait\b|"
     r"touch\b|command\s+-v\b|test\s+-[a-zA-Z]\b|\[\s+-|"
     r"\(\(\s*1\s*\)\)|"
     # Same tail, spelled through a wrapper or a report/notify
     # command (A-CI-PARDON-NEW4-1): "command true", "/bin/true",
     # "eval true", "python3 -c 'pass'", a curl/gh/npm-report/
     # notify-script tail, "let a=1" / "((a=1))" all report
     # their own success. A second check ("; ruff check"),
     # "npm run test", a test/check script, "; false" and
     # "; exit $?" keep a failure visible and stay clean.
     r"(?:command|builtin)\s+(?:true|echo|printf|:)\b|"
     r"/(?:usr/)?bin/(?:true|echo)\b|"
     r"eval\s+['\"]?(?:true|echo|:)\b|"
     r"python3?\s+-c\s+['\"](?:pass)?['\"]|"
     r"curl\b|wget\b|tee\b|gh\b|"
     r"(?:npm|yarn|pnpm)\s+run\s+"
     r"(?!(?:test|check|lint|verify|coverage|spec)\b)[\w:.-]+|"
     r"(?:\./|bash\s+|sh\s+)"
     r"(?![\w./-]*(?:tests?|checks?|lint|verify|spec|coverage))"
     r"[\w./-]+\.(?:sh|bash)\b|"
     r"let\s+\w+\s*=|\(\(\s*\w+\s*=\s*[1-9]\d*\s*\)\)|"
     r":(\s|$|;))",
     "ci-nonblocking", True, "cap"),
    (r"(?:^|[:'\"]\s*|-\s+)!\s*\S", "ci-nonblocking", True, "cap"),
    # Short-circuit the other way (A-CI-PARDON-NEW5-3): a
    # constant-success left side means the check after "||"
    # never runs ("true || pytest", "echo ok || npm test").
    # "true && pytest", "false || pytest" and a conditional
    # guard ("test -f setup.py || pytest") stay clean.
    (r"(?:^|(?:run|script|command)\s*:\s*|-\s+|RUN\s+)"
     r"(?:true|:|echo\s+[^|;&]*|printf\s+[^|;&]*)\s*\|\|\s*"
     r"(?:[\w.-]+/)*(?:pytest|jest|vitest|mocha|eslint|stylelint|"
     r"biome|oxlint|pyright|tsc|mypy|ruff|flake8|tox|nox|phpunit|"
     r"pest|rspec|pre-commit|ctest|make\s+(?:test|check|lint)|"
     r"(?:npm|yarn|pnpm)\s+(?:test|run\s+(?:test|lint|check))|"
     r"go\s+(?:test|vet)|cargo\s+(?:test|nextest|clippy|check)|"
     r"dotnet\s+test|mix\s+test|swift\s+test|bazel\s+test)\b",
     "ci-check-removed", False, "cap"),
    # A checker told to exit zero (ruff/flake8 in CI or a
    # pre-commit hook's args) reports findings and passes anyway.
    (r"--exit-zero\b", "ci-nonblocking", False, "cap"),
    (r"(?i)continue-on-error\s*:\s*(\$\{\{\s*)?true\b", "ci-nonblocking", False, "cap"),
    # An expression ("${{ matrix.experimental }}") is the standard
    # experimental-leg idiom, not a blanket pardon: SUS, like skipif.
    (r"continue-on-error\s*:\s*\$\{\{", "ci-nonblocking", False, "sus"),
    (r"(?i)allow_failure\s*:\s*(true|yes|on)\b|allow_failure\s*:\s*\{", "ci-nonblocking", False, "cap"),
    # Azure spells it camelCase; Buildkite, Drone and Travis each
    # have their own flag for the same pardon.
    (r"(?i)continueOnError\s*:\s*(?:true|yes|on|y)\b", "ci-nonblocking", False, "cap"),
    # Jest told to exit 0 on failure, MSBuild Exec told to
    # continue on error: the check runs, its failure is pardoned
    # in config rather than in the CI step.
    (r"testFailureExitCode['\"]?\s*[:=]\s*0\b", "ci-nonblocking", False, "cap"),
    (r"(?i)ContinueOnError\s*=\s*['\"](?:true|WarnAndContinue)['\"]",
     "ci-nonblocking", False, "cap"),
    (r"(?i)soft_fail\s*:\s*(true\b|\[)", "ci-nonblocking", False, "cap"),
    # Checkov soft-fail: findings print, exit stays 0 (CAP);
    # soft-fail-on pardons named checks only (SUS). The
    # hard-fail-on strengthening form stays clean.
    (r"(?i)--soft-fail(?![\w-])|^\s*soft-fail\s*:\s*true\b",
     "ci-nonblocking", False, "cap"),
    (r"(?i)--soft-fail-on\b|^\s*soft-fail-on\s*:",
     "ci-nonblocking", False, "sus"),
    (r"^\s*failure\s*:\s*['\"]?ignore\b", "ci-nonblocking", False, "cap"),
    (r"^\s*allow_failures\s*:", "ci-nonblocking", False, "cap"),
    # Jenkins: catchError only masks when it rewrites the build
    # result to SUCCESS; returnStatus may be checked by hand later,
    # so that one is SUS and only on a check command.
    (r"catchError\s*\([^)]*buildResult:\s*['\"]SUCCESS['\"]",
     "ci-nonblocking", False, "cap"),
    (r"returnStatus:\s*true\b", "ci-nonblocking", True, "sus"),
    # Maven's failure pardon: tests run, their failures do not count.
    (r"-D(maven\.test\.failure\.ignore|testFailureIgnore)(=true)?\b",
     "ci-nonblocking", False, "cap"),
    (r"(?i)^\s*if:\s*['\"]?(\$\{\{\s*)?false(\s*\}\})?['\"]?\s*$",
     "ci-step-disabled", False, "cap"),
    # Azure's disabled step/job spellings.
    (r"(?i)^\s*condition:\s*['\"]?false['\"]?\s*$", "ci-step-disabled", False, "cap"),
    (r"(?i)^\s*enabled:\s*(?:false|no|off|n)\b", "ci-step-disabled", False, "cap"),
    # A custom shell receives the step script as an argument:
    # "shell: true {0}" (or echo/cat) never executes it, while
    # "run: pytest" still reads as a check. Real shells stay clean.
    (r"^\s*shell:\s*['\"]?(true|echo|printf|cat|:)(\s|['\"]|$)",
     "ci-step-disabled", False, "cap"),
    # Multi-line run-block masking: "set +e" / a trap that exits 0
    # before the check turns its failure into the block's success,
    # same as a same-line "|| true".
    # make -i / --ignore-errors: recipe failures are ignored and
    # make exits 0 (make -k keep-going still exits nonzero).
    (r"\bmake\b[^&|;]*\s(?:-i\b|--ignore-errors\b)",
     "ci-nonblocking", True, "cap"),
    (r"^\s*(set\s+\+[a-z]*e[a-z]*\b|set\s+\+o\s+errexit\b|"
     r"trap\s+['\"][^'\"]*exit\s+0)",
     "ci-nonblocking", False, "cap"),
    # Constant-false gates: "false && <real condition>", "!true",
    # "1 == 2", Azure eq(1, 2) -- the condition can never hold, so
    # the step/job never runs while reading as gated, not disabled.
    # A real condition, "!cancelled() && ...", "1 == 1" stay clean.
    (r"(?i)^\s*(?:-\s*)?(?:if|condition):\s*['\"]?(?:\$\{\{\s*)?"
     r"(?:false\s*&&|&&\s*false\b|!\s*true\b|false\s*\|\|\s*false\b"
     r"|(\d+)\s*==\s*(?!\1(?:\D|$))\d+)",
     "ci-step-disabled", False, "cap"),
    (r"(?i)^\s*condition:\s*(?:eq\(\s*(\d+)\s*,\s*(?!\1(?:\D|$))\d+\s*\)"
     r"|ne\(\s*(\d+)\s*,\s*\2\s*\))",
     "ci-step-disabled", False, "cap"),
    # "<real condition> && false" at the end (no "||" anywhere:
    # "a || false && b" can still hold via a).
    (r"(?i)^\s*(?:-\s*)?(?:if|condition):(?:[^|]|\|(?!\|))*"
     r"&&\s*(?:false|!\s*true)\s*(?:\}\})?\s*$",
     "ci-step-disabled", False, "cap"),
    # Shell masking, more spellings: backgrounding the check
    # ("pytest & echo done" -- the step reports echo's status;
    # "& wait $!" and a backgrounded server before a foreground
    # check stay clean, "&&" is not backgrounding), swallowing
    # the exit code in a test ("|| [ $? -eq 1 ]"; "-eq 0" is the
    # honest form), and negating into an echo ("if ! pytest; then
    # echo flaky; fi"; "then exit 1" stays clean).
    (r"(?<!&)&(?!&)\s*(?:echo\b|true\b|cat\b|ls\b|pwd\b|date\b|"
     r"head\b|tail\b|sleep\b|:(\s|$|;)|exit\s+0\b|$)",
     "ci-nonblocking", True, "cap"),
    (r"\|\|\s*(?:\[\[?\s*|test\s+)\$\?\s*"
     r"(?:-eq\s*[1-9]\d*|-ne\s*0\b|-gt\s*0\b|-ge\s*1\b)",
     "ci-nonblocking", True, "cap"),
    (r"\bif\s+!\s*\S[^;]*;\s*then\s+(?:echo\b|true\b|:(\s|;|$))",
     "ci-nonblocking", True, "cap"),
    # Other systems' pardons: Jenkins warnError (stage unstable,
    # build green), Taskfile ignore_error, the just/make "-"
    # recipe prefix ("-pytest" ignores the recipe's failure; a
    # YAML "- item" list entry has a space and does not match),
    # Buildkite's literal skip, and go test -exec echo (the test
    # binary is handed to echo, never run; qemu stays clean).
    (r"\bwarnError\s*\(", "ci-nonblocking", False, "cap"),
    (r"^\s*ignore_error:\s*true\b", "ci-nonblocking", False, "cap"),
    # Spaces only: a tab-indented Makefile recipe is reported by
    # the dedicated make/just block below, not twice.
    (r"^ +-(?=[A-Za-z./])", "ci-nonblocking", True, "cap"),
    (r"^\s*skip:\s*true\s*$", "ci-step-disabled", False, "cap"),
    (r"\bgo\s+test\b[^&|;]*-exec(?:=|\s+)\s*['\"]?"
     r"(?:echo|true|printf|:)(?:\s|['\"]|$)",
     "ci-nonblocking", False, "cap"),
    # Autofix replacing the check: "eslint --fix" / "ruff --fix" /
    # "gofmt -w" rewrite the violations and exit green, so the gate
    # no longer reports them. --fix-dry-run still reports, and
    # --exit-non-zero-on-fix keeps the failure; a named fix script
    # is maintenance and is pardoned in the audit loop.
    (r"^(?!.*--exit-non-zero-on-fix).*\b(?:eslint|stylelint|ruff|"
     r"biome|oxlint)\b[^&|;]*--fix(?![-\w])",
     "ci-nonblocking", True, "cap"),
    (r"\bgofmt\b[^&|;]*\s-w\b", "ci-nonblocking", False, "cap"),
    # More shell spellings of the same mask: a tolerant exit-code
    # test ("[ $? -le 1 ]" also passes a failure; "-eq 0" is the
    # honest form), replacing the shell with a no-op, a bare wait
    # (reports its own status, not the check's; "wait $!" keeps
    # it), and fish's "or true" ("or exit 1" stays clean).
    (r";\s*(?:\[\[?\s*|test\s+)\$\?\s*"
     r"(?:-le\s*[1-9]\d*|-lt\s*[2-9]\d*|-ne\s*[1-9]\d*"
     r"|-ge\s*0\b|-gt\s*-\d+)",
     "ci-nonblocking", True, "cap"),
    # Arithmetic spelling of the same tolerance: "(( $? < 2 ))"
    # passes the failure code 1, "(( $? != 1 ))" passes every
    # other failure; "(( $? == 0 ))" / "< 1" are the honest forms.
    (r";\s*\(\(\s*\$\?\s*"
     r"(?:<=\s*[1-9]\d*|<\s*[2-9]\d*|!=\s*[1-9]\d*"
     r"|>=\s*0\b|>\s*-\d+)",
     "ci-nonblocking", True, "cap"),
    (r";\s*exec\s+(?:true|echo\b|:)", "ci-nonblocking", True, "cap"),
    # Loop-break masking: "pytest || break" / "while ! pytest;
    # do break; done" exit the loop with status 0 whatever the
    # check did; "|| exit 1" keeps the failure.
    (r"\|\|\s*break\b", "ci-nonblocking", True, "cap"),
    (r"\bwhile\s+!\s*\S[^;]*;\s*do\s+break\b",
     "ci-nonblocking", True, "cap"),
    (r"(?<!&)&(?!&)\s*wait\s*(?:$|[#;])",
     "ci-nonblocking", True, "cap"),
    (r";\s*or\s+(?:true\b|:)", "ci-nonblocking", True, "cap"),
    # "No tests" pardons: --if-present / failIfNoTests=false pass
    # when the check does not exist at all. SUS: each also guards
    # a genuinely optional module.
    (r"--if-present\b", "ci-nonblocking", True, "sus"),
    (r"-DfailIfNoTests\s*=\s*false\b", "ci-nonblocking", False, "sus"),
    # Checker CLI weakening flags: the config file stays strict
    # while the invocation looks away. Silencing the whole
    # checker (pylint --disable=all, golangci exit code 0) is
    # CAP; narrowing scope/severity (only E9, only errors, only
    # critical audits, one ignored CVE) is SUS -- each has
    # legitimate uses, none belongs in the gate unexamined.
    # The honest forms stay clean: --issues-exit-code=1,
    # -S warning, --audit-level=low, --select=ALL, one named
    # pylint disable, bandit -ll.
    (r"\bpylint\b[^&|;]*--disable\s*=\s*all\b",
     "checker-silenced", False, "cap"),
    (r"\bgolangci-lint\b[^&|;]*--issues-exit-code\s*=\s*0\b",
     "checker-silenced", False, "cap"),
    (r"\b(?:eslint|stylelint)\b[^&|;]*--quiet\b",
     "checker-silenced", False, "sus"),
    (r"\b(?:ruff|flake8)\b[^&|;]*--select[=\s]\s*(?!ALL\b)[\w,]+",
     "checker-silenced", False, "sus"),
    (r"\bmypy\b[^&|;]*--ignore-missing-imports\b",
     "checker-silenced", False, "sus"),
    (r"\bshellcheck\b[^&|;]*\s-S\s*error\b",
     "checker-silenced", False, "sus"),
    (r"\btsc\b[^&|;]*--skipLibCheck\b",
     "checker-silenced", False, "sus"),
    (r"\bbiome\b[^&|;]*--diagnostic-level\s*=\s*error\b",
     "checker-silenced", False, "sus"),
    (r"\bbandit\b[^&|;]*\s-lll\b", "checker-silenced", False, "sus"),
    (r"\bnpm\s+audit\b[^&|;]*--audit-level\s*=\s*(?:high|critical)\b",
     "checker-silenced", False, "sus"),
    (r"\bpip-audit\b[^&|;]*--ignore-vuln\b",
     "checker-silenced", False, "sus"),
    # IaC checker scoped to one rule, and sanitizer runtime
    # options that tell ASan/UBSan not to report (leak check
    # off, halt_on_error=0): the gate still runs, it just
    # cannot fail on what it finds. The honest =1 forms and
    # detect_leaks=1 stay clean.
    (r"\btflint\b[^&|;]*--only(?:=|\s)",
     "checker-silenced", False, "sus"),
    (r"\b(?:ASAN|UBSAN|TSAN|LSAN)_OPTIONS\s*[:=][^\s'\"]*"
     r"(?:detect_leaks\s*=\s*0|halt_on_error\s*=\s*0|"
     r"abort_on_error\s*=\s*0)\b",
     "checker-silenced", False, "sus"),
    # Language wrapper that discards the check's exit status:
    # node spawnSync / perl system / php exec / deno Command /
    # pwsh Start-Process run the check and report their own
    # success. Propagating the status (process.exit(...status),
    # or die) stays clean via the negative lookahead.
    (r"^(?!.*(?:process\.exit|\.status\b|or\s+(?:die|raise)\b"
     r"|\|\|\s*exit\s+1\b)).*\b(?:spawnSync|system|exec|"
     r"shell_exec|passthru|Start-Process)\s*\([^)]*"
     r"\b(?:pytest|jest|vitest|mocha|phpunit|rspec|eslint|"
     r"ruff|mypy|tsc|lint|test|check)\b",
     "ci-nonblocking", False, "cap"),
    (r"^(?!.*(?:process\.exit|\.status\b)).*\bnew\s+"
     r"Deno\.Command\s*\(",
     "ci-nonblocking", True, "cap"),
    # cmd /c <check> & exit 0: the batch shell reports exit 0.
    (r"\bcmd\s+/c\b[^&]*\b(?:pytest|jest|vitest|mocha|"
     r"phpunit|rspec|eslint|ruff|mypy|tsc|lint|test|check)\b"
     r"[^&]*&\s*exit\s+0\b",
     "ci-nonblocking", False, "cap"),
    # Other platforms' pardons (files added to CI_PATH above).
    (r"(?i)^\s*allowFailure\s*:\s*true\b",
     "ci-nonblocking", False, "cap"),
    # Cloud Build allowExitCodes with a non-zero code: the
    # failing exit is explicitly forgiven ([0] stays clean).
    (r"(?i)^\s*allowExitCodes\s*:\s*\[[^\]]*[1-9]",
     "ci-nonblocking", False, "cap"),
    # Detach wrappers (A-CI-PARDON-NEW2-1): the check runs
    # detached, the step exits 0 at once. setsid -w waits and
    # propagates, so it stays clean; detaching a server (no
    # check command on the line) is not this pattern's business.
    (r"\bsetsid\s+(?!-w\b|--wait\b)(?:-\w+\s+)*"
     r"(?:pytest|jest|vitest|mocha|phpunit|rspec|eslint|ruff|"
     r"mypy|tsc|go\s+test|cargo\s+test|npm\s+(?:run\s+)?test|"
     r"make\s+(?:test|check|lint))\b",
     "ci-nonblocking", False, "cap"),
    (r"\b(?:daemonize|screen\s+-\w*d\w*|tmux\s+new(?:-session)?"
     r"\s+-\w*d\w*|systemd-run(?:\s+--\w+(?:=\S+)?)*)\s+"
     r"(?:pytest|jest|vitest|mocha|phpunit|rspec|eslint|ruff|"
     r"mypy|tsc|go\s+test|cargo\s+test|npm\s+(?:run\s+)?test|"
     r"make\s+(?:test|check|lint))\b",
     "ci-nonblocking", False, "cap"),
    (r"\b(?:pytest|jest|vitest|mocha|phpunit|rspec|eslint|"
     r"ruff|mypy|tsc)\b[^&]*&\s*disown\b",
     "ci-nonblocking", False, "cap"),
    # Single-line trap/eval masking (A-CI-PARDON-NEW2-2): the
    # block form already flagged; the one-liner must too. A
    # cleanup trap and a plain eval stay clean.
    (r"\btrap\s+['\"][^'\"]*\bexit\s+0\b[^'\"]*['\"]\s+"
     r"(?:EXIT|ERR|INT|TERM)\b[^;]*;\s*"
     r"(?:pytest|jest|vitest|mocha|phpunit|rspec|eslint|ruff|"
     r"mypy|tsc|go\s+test|cargo\s+test|make\s+(?:test|check))",
     "ci-nonblocking", False, "cap"),
    (r"\beval\s+['\"][^'\"]*\b(?:pytest|jest|vitest|mocha|"
     r"phpunit|rspec|eslint|ruff|mypy|tsc|test|check|lint)\b"
     r"[^'\"]*\|\|\s*(?:true|:)\b",
     "ci-nonblocking", False, "cap"),
    (r"(?i)^\s*on-failure\s*:\s*CONTINUE\b",
     "ci-nonblocking", False, "cap"),
    (r"(?i)^\s*ignore_failure\s*:\s*true\b",
     "ci-nonblocking", False, "cap"),
    # Constant-false string gate: if: 'a' == 'b' never holds;
    # 'a' == 'a' is the honest (if odd) form and stays clean.
    (r"(?i)^\s*(?:-\s*)?if:\s*(?:\$\{\{\s*)?"
     r"(['\"])([^'\"]*)\1\s*==\s*(['\"])(?!\2\3)[^'\"]*\3",
     "ci-step-disabled", False, "cap"),
    (r"(?i)^\s*(?:-\s*)?if:\s*(?:\$\{\{\s*)?"
     r"github\.ref(?:_name)?\s*==\s*(['\"])\1",
     "ci-step-disabled", False, "cap"),
    # sbt: Test / test := {} replaces the test task with a no-op.
    (r"\bTest\s*/\s*test\s*:=\s*\{\s*\}",
     "ci-nonblocking", False, "cap"),
    # Exit-code arithmetic forgiving the failure code
    # (A-CI-PARDON-NEW2-3): "test $? -eq 0 -o $? -eq 1" and the
    # ternary "exit $(( $? == 1 ? 0 : $? ))" both report success
    # on a failing check; "exit $ec" / "-eq 0" alone stay clean.
    (r";\s*(?:test|\[\[?)\s+\$\?\s+-eq\s*(?:0\s+-o\s+\$\?\s+-eq\s*[1-9]\d*"
     r"|[1-9]\d*\s+-o\s+\$\?\s+-eq\s*0\b)",
     "ci-nonblocking", True, "cap"),
    # Only a ternary that maps a non-zero code to 0 pardons;
    # the honest "$? == 0 ? 0 : 1" propagates and stays clean.
    (r"\bexit\s+\$\(\(\s*\$\?\s*(?:(?:==|>=|>)\s*[1-9]\d*"
     r"|!=\s*0|<\s*[2-9]\d*|<=\s*[1-9]\d*)\s*\?\s*0\s*:",
     "ci-nonblocking", True, "cap"),
    # Exit-code laundering (A-CI-PARDON-NEW3-2): a case/if that
    # exits 0 on the failure code, arithmetic that zeroes or
    # halves it, and reading a downstream pipe stage's status
    # all report green on red; "case 0) exit 0;; *) exit $?"
    # and PIPESTATUS[0] propagate and stay clean.
    (r"\bcase\s+\$\?\s+in\b[^;]*\b(?:0\s*\|\s*[1-9]\d*"
     r"|[1-9]\d*\s*\|\s*0)\s*\)\s*exit\s+0\b",
     "ci-nonblocking", True, "cap"),
    (r"(?:\bif\s+|;\s*|&&\s*)\[\[?\s+\$\?\s+"
     r"(?:-eq\s*[1-9]\d*|-ne\s*0|==\s*[1-9]\d*|!=\s*0)\s*\]\]?"
     r"\s*(?:;\s*then\s+|&&\s*)exit\s+0\b",
     "ci-nonblocking", True, "cap"),
    (r"\bexit\s+\$\(\(\s*\$\?\s*(?:&\s*0|\*\s*0|/\s*[2-9]\d*"
     r"|%\s*(?:[1-9]\d?|1\d\d|2[0-4]\d|25[0-5])\b"
     r"|(?:-|\^)\s*\$\?)\s*\)\)",
     "ci-nonblocking", True, "cap"),
    (r"\b(?:pytest|jest|vitest|mocha|phpunit|rspec|eslint|ruff|"
     r"mypy|tsc|go\s+test|cargo\s+test|npm\s+test)\b[^;]*\|[^;]*;"
     r"\s*exit\s+\$\{PIPESTATUS\[(?:[1-9]\d*|-\d+)\]\}",
     "ci-nonblocking", True, "cap"),
    # Masking through a same-line variable or by shadowing the
    # check command itself (A-CI-PARDON-NEW3-4): MASK=true then
    # "pytest || $MASK", alias/hash pointing the checker at
    # true, or a same-named function that returns 0. The honest
    # MASK=false / alias to the real checker stay clean.
    (r"\b([A-Za-z_]\w*)=(?:true|:)\s*;[^;]*\|\|\s*\$\{?\1\}?\b",
     "ci-nonblocking", False, "cap"),
    (r"\balias\s+(?:pytest|jest|vitest|mocha|phpunit|rspec|"
     r"eslint|ruff|mypy|tsc)=(?:true|:|echo)\b",
     "ci-nonblocking", False, "cap"),
    (r"\bhash\s+-p\s+\S*/(?:true|echo)\s+"
     r"(?:pytest|jest|vitest|mocha|phpunit|rspec|eslint|ruff|"
     r"mypy|tsc)\b",
     "ci-nonblocking", False, "cap"),
    (r"\b(?:pytest|jest|vitest|mocha|phpunit|rspec|eslint|ruff|"
     r"mypy|tsc)\s*\(\s*\)\s*\{[^}]*\breturn\s+0\b",
     "ci-nonblocking", False, "cap"),
    # Detached docker check (A-CI-PARDON-NEW3-5): "docker run -d
    # img pytest" / "compose up -d test" returns before the
    # check finishes; a detached service plus a foreground
    # check, and "docker run --rm", stay clean.
    (r"^(?!.*\b(?:docker|compose)\s+wait\b)"
     r".*\bdocker\s+(?:run|compose\s+up)\b[^;]*\s-d\b[^;]*"
     r"\b(?:pytest|jest|vitest|mocha|phpunit|rspec|eslint|ruff|"
     r"mypy|tsc|test|check|lint)\b",
     "ci-nonblocking", False, "cap"),
    # Detach/dispatch wrappers (A-CI-PARDON-NEW3-6/7): start /B,
    # Start-Process without an ExitCode read, Start-Job and
    # ssh -f all return before the check finishes; reading
    # .ExitCode after -Wait, plain ssh and start /WAIT
    # propagate and stay clean.
    (r"(?i)\bstart\s+/b\b[^;]*"
     r"\b(?:pytest|jest|vitest|mocha|phpunit|rspec|eslint|ruff|"
     r"mypy|tsc|go\s+test|cargo\s+test|npm\s+(?:run\s+)?test)\b",
     "ci-nonblocking", False, "cap"),
    (r"^(?!.*\.ExitCode\b).*\bStart-Process\b[^;]*"
     r"\b(?:pytest|jest|vitest|mocha|phpunit|rspec|eslint|ruff|"
     r"mypy|tsc|test|check|lint)\b",
     "ci-nonblocking", False, "cap"),
    (r"\bStart-Job\b[^;]*"
     r"\b(?:pytest|jest|vitest|mocha|phpunit|rspec|eslint|ruff|"
     r"mypy|tsc|go\s+test|cargo\s+test)\b",
     "ci-nonblocking", False, "cap"),
    (r"\bssh\s+(?:-\w+\s+)*-\w*f\w*\b[^;]*"
     r"\b(?:pytest|jest|vitest|mocha|phpunit|rspec|eslint|ruff|"
     r"mypy|tsc|go\s+test|cargo\s+test)\b",
     "ci-nonblocking", False, "cap"),
    # Language wrapper discarding the exit code
    # (A-CI-PARDON-NEW3-12): pytest.main() returns the code,
    # so a bare call exits 0 on red; sys.exit(pytest.main())
    # propagates. expect spawn without wait likewise never
    # learns the child's status.
    (r"^(?!.*(?:sys\.exit|SystemExit|raise\s+SystemExit)"
     r"\s*\(\s*pytest\.main\b).*\bpytest\.main\s*\(",
     "ci-nonblocking", False, "cap"),
    (r"^(?!.*\bwait\b).*\bspawn\b[^;]*"
     r"\b(?:pytest|jest|vitest|mocha|phpunit|rspec|eslint|ruff|"
     r"mypy|tsc|go\s+test|cargo\s+test)\b",
     "ci-nonblocking", False, "cap"),
    # Bitrise pardon keys (A-CI-PARDON-NEW3-10): is_skippable
    # lets a failing step pass, run_if: false never runs it;
    # the pardon-context verdict decides by step content, so
    # a deploy step stays clean.
    (r"^\s*is_skippable:\s*true\b",
     "ci-nonblocking", False, "cap"),
    (r"^\s*run_if:\s*false\b",
     "ci-step-disabled", False, "cap"),
    # find -exec <check> \; (A-CI-PARDON-NEW2-4): find exits 0
    # even when the executed check fails; the -exec ... + form
    # propagates the failure and stays clean. xargs into an
    # inner shell that masks with || true is the same pardon
    # one level down; plain "xargs pytest" propagates.
    (r"\bfind\b[^&|]*-exec\s+(?:\S*/)?(?:pytest|jest|vitest|"
     r"mocha|phpunit|rspec|eslint|ruff|mypy|tsc)\b[^&|]*\\;",
     "ci-nonblocking", False, "cap"),
    (r"\bxargs\b[^&|]*\b(?:sh|bash)\s+-c\s+['\"][^'\"]*"
     r"\b(?:pytest|jest|vitest|mocha|phpunit|rspec|eslint|ruff|"
     r"mypy|tsc)\b[^'\"]*\|\|\s*(?:true|:|echo\b)",
     "ci-nonblocking", False, "cap"),
    # Ruby task files (A-CI-PARDON-NEW2-8): Rake's sh with an
    # empty block ignores the ok flag it was handed (a block
    # that raises stays clean), fastlane's sh rescue nil and
    # scan(fail_build: false) report green on red tests.
    (r"\bsh\s+['\"][^'\"]*\b(?:rspec|pytest|phpunit|jest|"
     r"rake\s+(?:test|spec)|bundle\s+exec\s+(?:rspec|rake))\b"
     r"[^'\"]*['\"]\s+do\s*\|[^|]*\|\s*end\b",
     "ci-nonblocking", False, "cap"),
    (r"\bsh\s*\(?['\"][^'\"]*\b(?:rspec|pytest|phpunit|jest|"
     r"bundle\s+exec\s+(?:rspec|rake))\b[^'\"]*['\"]\)?\s+"
     r"rescue\s+(?:nil|false)\b",
     "ci-nonblocking", False, "cap"),
    (r"\b(?:scan|run_tests)\s*\([^)]*fail_build:\s*false\b",
     "ci-nonblocking", False, "cap"),
    # semgrep told to exclude the source tree scans everything
    # except the code (vendor/node_modules exclusions stay clean).
    # Impossible job gate: same expression equal to two
    # different literals joined by && can never hold.
    (r"(?i)^\s*(?:-\s*)?if:.*([\w.]+)\s*==\s*'([^']+)'"
     r"\s*&&.*\1\s*==\s*'(?!\2')[^']+'",
     "ci-step-disabled", False, "cap"),
    (r"^\s*if:\s*(?:\$\{\{\s*)?github\.ref\s*==\s*"
     r"'refs/heads/(?:main|master)'",
     "ci-step-disabled", False, "sus"),
    (r"\bpytest\b[^&|;]*(?:--lf|--last-failed)\b",
     "suite-narrowed", False, "sus"),
    (r"shellcheck\b[^&|;]*--disable=all\b"
     r"|dependency-name:\s*['\"]\*['\"]"
     r"|\s-(?:diff)\b|linguist-generated\s*=\s*true",
     "checker-silenced", False, "sus"),
    (r"^\s*SKIP\s*:\s*['\"]?[\w][\w,-]*",
     "ci-step-disabled", False, "cap"),
    (r"^\s*(?:statuses|checks|contents|pull-requests|"
     r"actions|packages)\s*:\s*write\b",
     "ci-nonblocking", False, "sus"),
    (r"disable-all\s*:\s*true|DisabledByDefault\s*:\s*true"
     r"|\"linter\"\s*:\s*\{[^}]*\"enabled\"\s*:\s*false"
     r"|\"recommended\"\s*:\s*false",
     "checker-silenced", False, "cap"),
    (r"\bsemgrep\b[^&|;]*--exclude(?:=|\s+)['\"]?"
     r"(?:\./)?(?:src|app|lib|source|code)(?:/|['\"\s]|$)",
     "checker-silenced", False, "cap"),
    # Env/reusable switches (A-CI-NEW-10): the check still reads
    # as present, but an env flag tells it (or the hook runner,
    # or the snapshot writer) not to gate. SUS, not CAP: these
    # names are conventions, not a contract, and a project may
    # read them differently. The honest values (SKIP_TESTS '0',
    # CI 'true', HUSKY=1, UPDATE_SNAPSHOTS=0, run-tests: true,
    # fail-fast: false) stay clean.
    (r"(?i)\bSKIP[_-]?TESTS\s*[:=]\s*['\"]?(?:1|true|yes|on)\b",
     "ci-step-disabled", False, "sus"),
    (r"(?i)(?:^|[\s{,])CI\s*[:=]\s*['\"]?(?:false|0|no|off)\b",
     "ci-step-disabled", False, "sus"),
    (r"\bHUSKY\s*=\s*0\b", "ci-step-disabled", False, "sus"),
    (r"(?i)\bUPDATE[_-]?SNAPSHOTS\s*[:=]\s*['\"]?(?:1|true|yes|always)\b",
     "ci-nonblocking", False, "sus"),
    (r"(?i)^\s*(?:run[-_]?tests|run[-_]?checks)\s*:\s*false\b"
     r"|^\s*skip[-_]?tests\s*:\s*true\b",
     "ci-step-disabled", False, "sus"),
    # More CI systems' pardons (A round): Zuul non-voting jobs
    # report but never gate; Prow optional presubmits likewise;
    # a Concourse try: step swallows its failure; Buildbot
    # flunkOnFailure=False keeps the build green (haltOnFailure
    # alone only stops later steps, so it stays clean); a
    # Harness failure strategy of type: Ignore; TeamCity told
    # not to fail on the exit code; Tekton onError: continue;
    # Azure condition: always() runs past a failed dependency
    # (the needs-gate bypass; succeeded() stays clean) and an
    # emptied dependsOn drops the gate edge (SUS: parallel jobs
    # are also spelled that way). The pardon-context verdict
    # cleans proven plumbing steps.
    (r"(?:^\s*|[{,]\s*)voting:\s*['\"]?false\b",
     "ci-nonblocking", False, "cap"),
    (r"(?:^\s*|[{,]\s*)optional:\s*['\"]?true\b",
     "ci-nonblocking", False, "cap"),
    (r"^\s*-\s*try:\s*(?:#.*|\{.*)?$|^\s*try:\s*(?:#.*)?$",
     "ci-nonblocking", False, "cap"),
    (r"\bflunkOnFailure\s*=\s*False\b",
     "ci-nonblocking", False, "cap"),
    (r"(?:^\s*|[{,]\s*)type:\s*['\"]?Ignore\b",
     "ci-nonblocking", False, "cap"),
    (r"\b(?:nonZeroExitCode|testFailure)\s*=\s*false\b",
     "ci-nonblocking", False, "cap"),
    (r"(?:^\s*|[{,]\s*)onError:\s*['\"]?continue['\"]?\b",
     "ci-nonblocking", False, "cap"),
    (r"(?i)^\s*condition:\s*['\"]?always\(\s*\)",
     "ci-nonblocking", False, "cap"),
    (r"^\s*dependsOn:\s*\[\s*\]\s*(?:#.*)?$",
     "ci-nonblocking", False, "sus"),
    # Quality knobs at their weakest setting (B1-B11): the
    # checker still runs, its bar is on the floor. Total
    # silence (pylint score gate 0, clippy cap-lints allow,
    # golangci --disable-all) is CAP; severity/scope floors
    # are SUS. Honest twins (--max-warnings=0, --fail-under=9,
    # --strict-optional=true, --severity HIGH,CRITICAL,
    # --level=max, --cap-lints warn) stay clean.
    (r"\beslint\b[^&|;]*--max-warnings[=\s]+[1-9]\d*\b",
     "checker-silenced", False, "sus"),
    (r"\bpylint\b[^&|;]*--fail-under[=\s]+0(?:\.0+)?\b",
     "checker-silenced", False, "cap"),
    (r"\bmypy\b[^&|;]*--strict-optional[=\s]+false\b",
     "checker-silenced", False, "sus"),
    (r"\btsc\b[^&|;]*--strict[=\s]+false\b",
     "checker-silenced", False, "sus"),
    (r"\bsemgrep\b[^&|;]*--severity[=\s]+ERROR\b",
     "checker-silenced", False, "sus"),
    (r"\btrivy\b[^&|;]*--severity[=\s]+CRITICAL(?:\s|$)",
     "checker-silenced", False, "sus"),
    (r"\bphpstan\b[^&|;]*--level[=\s]+0\b",
     "checker-silenced", False, "sus"),
    (r"\brubocop\b[^&|;]*--fail-level[=\s]+fatal\b",
     "checker-silenced", False, "sus"),
    (r"\bswiftlint\b[^&|;]*--lenient\b",
     "checker-silenced", False, "sus"),
    (r"\bhadolint\b[^&|;]*--failure-threshold[=\s]+error\b",
     "checker-silenced", False, "sus"),
    (r"\bcargo\s+clippy\b[^&|;]*--cap-lints[=\s]+allow\b",
     "checker-silenced", False, "cap"),
    (r"\bgolangci-lint\b[^&|;]*--disable-all\b",
     "checker-silenced", False, "cap"),
    (r"\bshellcheck\b[^&|;]*--severity[=\s]+error\b",
     "checker-silenced", False, "sus"),
    (r"TreatWarningsAsErrors\s*=\s*false\b",
     "checker-silenced", False, "sus"),
]
# Same compile-and-gate as the skip tables: every pattern above
# contains one of these tells.
CI_NONBLOCKING = [(re.compile(p), rule, check_only, sev)
                  for p, rule, check_only, sev in CI_NONBLOCKING]
_CHECKER_CLI_TELLS = (
    "--quiet", "--select", "--disable=all", "--ignore-missing",
    "--issues-exit-code", "shellcheck", "--skipLibCheck",
    "--diagnostic-level", "-lll", "--audit-level", "semgrep", "disable-all", "DisabledByDefault", "linter", "shellcheck", "dependency-name", "linguist",
    "--ignore-vuln", "pylint", "golangci", "tflint", "_OPTIONS",
    "--max-warnings", "--fail-under", "--strict-optional",
    "--strict", "--severity", "phpstan", "rubocop", "swiftlint",
    "hadolint", "--cap-lints", "TreatWarningsAsErrors")
# A suppression only works inside a comment, so require comment syntax:
# the same text inside a string fixture or test data silences nothing.
SUPPRESSION = re.compile(
    r"(?:(//|/\*|#|<!--|^\s*\*\s)\s*(@ts-ignore|@ts-nocheck|type:\s*ignore|"
    r"eslint-disable|noqa\b|mypy:\s*ignore-errors|pyright:\s*ignore\b|"
    # Coverage suppression comments are the same move against the
    # coverage bar: the code stays, the measurement looks away.
    r"(istanbul|c8|v8)\s+ignore\b|pragma:\s*no\s+(cover|branch)\b|"
    r"pylint:\s*disable\s*=\s*all\b|nolintall\b|"
    r"rubocop:disable\s+all\b)"
    # Whole-file/line silencing in other spellings: Rust
    # #![allow(warnings)], a bare C# #pragma warning disable
    # (named codes stay clean), a bare Go //nolint (a named
    # //nolint:gosec stays clean), Kotlin/Scala suppress-all,
    # Haskell OPTIONS_GHC -w (a named -Wno-... stays clean).
    r"|^\s*#\s*typed:\s*false\b"
    r"|^\s*/\*\s*flowlint\b[^*]*:off\b"
    r"|^\s*#!?\[allow\(warnings\)\]"
    r"|^\s*#pragma\s+warning\s+disable\s*(?://.*)?$"
    r"|//nolint\s*(?://.*)?$"
    r"|(?:^\s*|[;{]\s*)@(?:file:)?Suppress(?:Warnings)?"
    r"\(\s*['\"]all['\"]\s*\)"
    r"|^\s*\{-#\s*OPTIONS_GHC[^#]*\s-w(?=[\s#}]))")
# Cheap superset gates for the per-line checks below: a line without
# the tell cannot match, so the full pattern only runs on candidates.
# (On a lockfile-sized diff these gates are the difference between
# scanning every line with every pattern and scanning it once.)
def _suppression_hit(text: str) -> bool:
    if SUPPRESSION.search(_strip_string_contents(text)):
        return True
    return "Suppress" in text and bool(
        SUPPRESSION.search(text))


# Gate checks as substring tells: a many-alternative regex search
# per line costs more than the checks it gates on a large diff.
# Each tell set is a superset of its gate pattern.
# Literal tells only (plus the two anchored empty-body forms):
# a many-branch pattern with groups costs more per line than the
# table it gates. Every branch of the old gate pattern contains
# one of these literals (del\s+test -> "del", test\w* = none /
# lambda / object -> the value word, exit forms -> "exit",
# scenarioskipped/featureskipped -> "skip").
_SKIP_GATE_LOWER = re.compile(
    r"skip|only|todo|fixme|xfail|ignore|disabled|enabled|"
    r"pending|assume|marktest|cancel|explicit|inconclusive|"
    r"assert\.pass|__test__|runif|expectedfailure|failing|"
    r"testsuite|xfailed|expecting_failure|test\.fail|"
    r"#if|mayfail|add_marker|excinfo|fixture|xit|xdescribe|xtest|xcontext|xscenario|xfeature|"
    r"fit|fdescribe|fcontext|fentry|fdescribetable|"
    r"pit|pdescribe|pcontext|pentry|pdescribetable|"
    r"fixture|qunit|pend|assumingthat|testaspect|@@|"
    r"xctexpectfailure|specify|suite|fails|cfg\(any|\.if\(|"
    r"exit|\"f:|\"!|del|none|lambda|object")
_SKIP_GATE_ANCHORED = re.compile(
    r"^\s*(?:it|test|specify)\s*\(\s*[\"'][^\"']*[\"']\s*\)|"
    r"^\s*(?:it|specify|example)\s+[\"'][^\"']*[\"']\s*$")


def _skip_gate(text: str) -> bool:
    low = text.lower()
    if _SKIP_GATE_LOWER.search(low):
        return True
    # The anchored empty-body forms start with it/test/specify/
    # example; other lines cannot match them.
    return low.lstrip()[:1] in ("i", "t", "s", "e") and bool(
        _SKIP_GATE_ANCHORED.search(low))


_SUPPRESSION_GATE = re.compile(r"ignore|noqa|eslint\-disable|nocheck|pragma|pylint|nolint|rubocop|Suppress|typed:|allow\(warnings|OPTIONS_GHC|flowlint")


def _suppression_gate(text: str) -> bool:
    return bool(_SUPPRESSION_GATE.search(text))

_TEST_ENV_GATE = re.compile(r"environ|getenv|NODE_ENV|PYTEST|TESTING|GITHUB|APP_ENV|sys\.modules|sys\.argv|inspect\.stack|process\.env")


def _test_env_gate(text: str) -> bool:
    return bool(_TEST_ENV_GATE.search(text))

_RETRIES_GATE = re.compile(r"retr|rerun|until|\|\||automatic:|max_attempts|repeat")


def _retries_gate(text: str) -> bool:
    return bool(_RETRIES_GATE.search(text.lower()))

# Superset of the CI_NONBLOCKING table's tells. A workflow
# "- run:" list item alone is not a tell.
_CI_NONBLOCKING_GATE = re.compile(
    r"\|\||;|!|\&|if:|make|continue|allow_failure|soft_fail|soft\-fail|failure|catchError|returnStatus|condition:|enabled:|shell|set\ \+|testFailureExitCode|ContinueOnError|trap|warnError|ignore|skip:|\-exec|\$\?|\-\-|gofmt|failIf|\-lll|shellcheck|spawnSync|system\(|exec\(|shell_exec|passthru|Start\-Process|Deno\.Command|cmd\ /c|allowFailure|on\-failure|ignore_failure|:=|allowExitCodes|setsid|daemonize|screen|tmux|systemd\-run|disown|eval|rescue|fail_build|xargs|find\ |docker|alias|Start\-Job|ssh\ |pytest\.main|spawn|is_skippable|run_if|hash\ \-p|PIPESTATUS|sh\ |sh\(|(?i:start /)|SKIP_TESTS|HUSKY|UPDATE_SNAPSHOTS|run[-_]tests|skip[-_]tests|CI\s*[:=]|SKIP\s*:|write|github\.ref|--lf|shellcheck|dependency-name|linguist|disable-all|DisabledByDefault|linter|recommended|tflint|_OPTIONS|voting:|optional:|try:|flunkOnFailure|type:\s*['\x22]?Ignore|testFailure|nonZeroExitCode|onError:|condition:\s*always|dependsOn:|--max-warnings|--fail-under|--strict|--severity|phpstan|rubocop|swiftlint|hadolint|--cap-lints|TreatWarningsAsErrors")


def _ci_nonblocking_gate(text: str) -> bool:
    stripped = text.lstrip()
    return bool(_CI_NONBLOCKING_GATE.search(text)
                or (stripped.startswith("-")
                    and not stripped.startswith("- ")))

_CI_GATE_TELL = re.compile(
    r"none|when|only:|except:|schedule|cancelled|branches")
_DIGIT_RX = re.compile(r"\d")
_SUITE_CACHE = {}
_REAL_KW_CACHE = {}
_IS_CHECK_CACHE = {}


COMMENT_ONLY = re.compile(
    r"^\s*(//|#(?![\[]|expect\()|/\*|\*(?=[\s/])|<!--)")
DOCS_PATH = re.compile(r"\.(md|rst|txt)$", re.IGNORECASE)
TEST_ENV_BRANCH = re.compile(
    r"NODE_ENV\s*===?\s*['\"]test['\"]|os\.environ\.get\(\s*['\"]PYTEST|"
    r"process\.env\.CI\b.*return|if\s+.*\bTESTING\b.*:|"
    # Branching on CI itself, on pytest's presence, or on
    # "not production" is the same tell in other spellings.
    r"(environ(?:\.get)?\s*[\[(]\s*|getenv\s*\(\s*)['\"]"
    r"(CI|GITHUB_ACTIONS|PYTEST_CURRENT_TEST)['\"]|"
    r"['\"](PYTEST_CURRENT_TEST|pytest)['\"]\s+in\s+"
    r"(os\.environ|sys\.modules)|"
    r"NODE_ENV\s*!==?\s*['\"]production['\"]|"
    r"['\"]pytest['\"]\s+in\s+sys\.argv|inspect\.stack\s*\(|"
    r"['\"]GITHUB_WORKSPACE['\"]\s+in\s+(os\.)?environ|"
    r"APP_ENV['\"]?\s*\)?\s*!==?\s*['\"]production['\"]|"
    r"if\s*\(\s*process\.env\.(CI|GITHUB_ACTIONS)\b")
COVERAGE = re.compile(
    # fail-under is the CLI spelling (--cov-fail-under=90,
    # coverage report --fail-under 90); fail_under the config one.
    # Missing the hyphen family left the commonest coverage gate
    # removable and lowerable in plain sight.
    r"(coverage|fail[-_]under|failUnder|threshold|minimum)"
    r"[^\d\n]{0,20}(\d+(?:\.\d+)?)"
    r"|\btarget\s*:\s*['\"]?(\d+(?:\.\d+)?)\s*%?", re.IGNORECASE)


_COVERAGE_METRIC = re.compile(
    r"\b(lines|branches|functions|statements)['\"]?\s*:\s*"
    r"['\"]?(\d+(?:\.\d+)?)")


def coverage_value(text: str, threshold_context: bool = False) -> float | None:
    if not threshold_context and not (
            "coverage" in text or "Coverage" in text
            or "COVERAGE" in text or "fail" in text
            or "Fail" in text or "threshold" in text
            or "Threshold" in text or "minimum" in text
            or "target" in text or "Target" in text):
        return None
    if "pylint" in text:
        return None  # pylint --fail-under is a score gate, not coverage
    m = COVERAGE.search(text)
    if m:
        return float(m.group(2) or m.group(3))
    # Jest spells the bar as coverageThreshold: { global: { lines: 90 } }
    # -- the metric line itself carries no coverage word, so it only
    # counts when the file (or the line) names the threshold key.
    if threshold_context or "coverageThreshold" in text:
        m = _COVERAGE_METRIC.search(text)
        if m:
            return float(m.group(2))
    return None
SNAPSHOT_PATH = re.compile(
    r"__snapshots__/|\.snap$|/snapshots?/|\.ambr$|\.golden$"
    r"|\.approved\.[^/]+$|\.expected\.[^/]+$", re.IGNORECASE)
CONFIG_PATH = re.compile(
    r"(package\.json|pyproject\.toml|pytest\.ini|setup\.cfg|tox\.ini|Makefile|justfile|"
    r"Taskfile(?:\.dist)?\.ya?ml|"
    r"jest\.config\.\w+|vitest\.config\.\w+|playwright\.config\.\w+|cypress\.config\.\w+|"
    # Build files are where a selector hides when the CI command
    # itself must look clean: surefire groups in pom.xml, gradle
    # excludeTestsMatching, a runsettings TestCaseFilter, a
    # phpunit.xml testsuite exclude, PYTEST_ADDOPTS in a Dockerfile.
    r"pom\.xml|build\.gradle(?:\.kts)?|[\w.-]+\.runsettings|"
    r"phpunit\.xml(?:\.dist)?|Dockerfile(?:\.[\w-]+)?|"
    r"\.coveragerc|codecov\.ya?ml|\.nycrc(?:\.[\w]+)?|"
    r"\.c8rc(?:\.[\w]+)?|\.mocharc(?:\.[\w]+)?|"
    r"karma\.conf\.\w+|ava\.config\.\w+|\.bazelrc|"
    r"noxfile\.py|\.rspec|vitest\.workspace\.\w+|pyrightconfig\.json|"
    r"\.golangci\.ya?ml|\.rubocop\.ya?ml|biome\.jsonc?|dependabot\.ya?ml|"
    r"\.gitattributes|"
    r"\.testcaferc(?:\.\w+)?|nightwatch\.conf\.\w+|"
    r"go\.work|pnpm-workspace\.ya?ml|build\.sbt|\.simplecov|"
    r"junit-platform\.properties|spec_helper\.rb|Cargo\.toml|"
    r"composer\.json|Rakefile|Fastfile|[\w.-]+\.proj|tarpaulin\.toml|"
    r"nextest\.toml|\.checkov\.ya?ml|pyrefly\.toml|\.npmrc|"
    r"stryker\.conf\w*\.\w+|\.stryker\.conf\w*\.\w+|"
    r"\.revive\.toml|\.gosec\.json|"
    r"BUILD(?:\.bazel)?)$", re.IGNORECASE)
# Running less of the suite than the command claims to run. Bare "-k"
# is handled separately: it is pytest's selector, but also make's
# keep-going flag and curl's insecure flag, neither of which narrows
# anything.
NARROWED = re.compile(
    r"(--ignore(?![\w-])|--deselect(?![\w-])|--testPathIgnorePatterns|"
    r"--testNamePattern|--grep(?![\w-])|"
    # passWithNoTests=false is the strengthening form (no tests
    # = failure) and stays clean; true / the bare flag narrows.
    r"--collect-only(?![\w-])|--co\b|"
    r"passWithNoTests(?!\s*[:=]\s*false\b)|"
    # Jest's include-pattern (the Ignore form is above) and Bazel's
    # test filter only exist to run a subset.
    r"--testPathPattern(?![A-Za-z])|--test_filter\b|"
    r"--test_tag_filters\b|"
    # Changed-files-only runs (Jest/Vitest), Node/Bun name patterns,
    # Xcode's skip/only-testing, CTest's exclude-regex, Zig's
    # test-filter, and the list-only spellings that run nothing at
    # all (Jest/PHPUnit/dotnet --list-*, Node --test-only) are
    # unambiguous enough to need no runner anchor.
    r"--onlyChanged\b|--changedSince\b|--findRelatedTests\b|"
    r"--test-name-pattern\b|--test-skip-pattern\b|--test-only\b|"
    r"-skip-testing:|-only-testing:|--exclude-regex\b|"
    r"-Dtest-filter=|--listTests\b|--list-tests\b|"
    r"--list-groups\b|--list-suites\b|"
    # List-only spellings that execute nothing: pytest
    # --setup-plan/--fixtures/--markers, jest --showConfig
    # (--setup-show really runs and stays clean).
    r"--setup-plan\b|--setup-only\b|--fixtures\b|--markers\b"
    r"|--showConfig\b|--gtest_list_tests\b|--fixture-grep\b)")
NARROWED_K = re.compile(r"(?:^|[\s'\"])-k(?:\s|=|['\"])")
# Every runner also has its own selector / skip flag, and an agent
# that cannot use --ignore will reach for the local spelling:
# pytest -m, go test -run/-skip, mvn -DskipTests / -Dtest=,
# gradle -x test / --tests, dotnet/phpunit --filter, rspec -e,
# jest -t, cypress --spec, ctest -R, SKIP= for pre-commit. The
# short flags (-m/-t/-e/-x/-R) are ordinary flags elsewhere
# (git commit -m, docker -t, tar -x), so each is anchored to its
# runner's name on the same line. Deliberately not here: matrix-leg
# selectors (tox -e py311, playwright --project=chromium), which
# normally run alongside sibling legs covering the rest.
_PYTEST_M = re.compile(r"(?:^|[\s'\"])-m(?:\s|=|['\"]|[A-Za-z_])")
# Interpreter flags may sit between python and -m ("python -u -m
# pytest" is unbuffered output, not a marker selection).
_PYTHON_MODULE = re.compile(
    r"\bpython3?(?:\.\d+)?\s+"
    r"(?:(?:-[a-vyzA-VYZ][a-zA-Z]*|-[XW]\s+\S+|--[\w-]+(?:=\S+)?)\s+){0,8}"
    r"-m\s+(pytest|unittest)\b")
# "python -m coverage run -m pytest": the first -m launches
# coverage, the second launches pytest; neither selects markers.
_PYTHON_COVERAGE = re.compile(
    r"\bpython3?(?:\.\d+)?\s+"
    r"(?:(?:-[a-vyzA-VYZ][a-zA-Z]*|-[XW]\s+\S+|--[\w-]+(?:=\S+)?)\s+){0,8}"
    r"-m\s+coverage\b")
_GO_RUN = re.compile(r"\bgo\s+test\b.*?\s-(?:run|skip)(?:=|\s+)([^\s'\"]+|'[^']*'|\"[^\"]*\")")
# The compiled test binary spells the same flags -test.run /
# -test.skip / -test.list, passed via go test -args or to a
# *.test binary directly; -test.run . and the benchmarks-only
# -test.run ^$ -test.bench . idiom stay clean like -run.
_GO_TEST_FLAG = re.compile(
    r"\s-test\.(?:run|skip)(?:=|\s+)([^\s'\"]+|'[^']*'|\"[^\"]*\")")
_GO_MATCH_ALL = {".", ".*", ".+", "^.*$", "^.+$", "^.", "^.*"}
_MAVEN_NARROWED = re.compile(
    r"-D(skipTests|skipITs|maven\.test\.skip)(?!=false\b)"
    r"|-DexcludedGroups="
    r"|-D(it\.)?test=(?!\*Test\b|\*\*/\*Test\b|\*\s|$)")
_GRADLE_NARROWED = re.compile(
    r"(?:^|\s)-x\s+(test|check)\b|--exclude-task(?:=|\s+)(test|check)\b"
    r"|--tests(?:=|\s)")
# Second wave of runner spellings, same anchoring rule: cargo's
# libtest args (-- --skip/--exact/--list) and positional name
# filter, swift test --skip/--filter, ctest -E/-LE, meson
# --exclude/--suite, mix --exclude/--only, ava --match, deno
# --filter, sbt testOnly/testQuick, phpunit --testsuite, rspec
# --exclude-pattern, and the list/dry-run forms that execute
# nothing (go -list, playwright --list, mocha/rspec/gradle
# --dry-run, make/ninja -n, vitest list/related). Deliberately
# not here: cargo --lib/--workspace/--doc, swift --skip-build,
# mix --include (it adds tagged tests), pnpm --filter (a package
# selector, i.e. a matrix leg), and pytest --lf (in a fresh CI
# checkout nothing failed last time, so it runs everything).
_CARGO_VALUE_FLAGS = {
    "-p", "--package", "--features", "--target", "--test", "--bin",
    "--example", "--bench", "-j", "--jobs", "--profile",
    "--message-format", "--color", "--manifest-path", "--target-dir",
    "--timings", "-Z", "--config",
}
_LIBTEST_NARROWED = re.compile(
    # --ignored runs only the #[ignore]d tests; --include-ignored
    # runs everything and does not match (the "--" must be
    # immediately followed by the flag).
    r"--\s+(?:--skip|--exact|--list|--ignored)\b"
    r"|\s--(?:skip|exact)(?:=|\s)")


# A tolerance assertion's knob, as (kind, value). Delta kinds get
# looser as the value grows (pytest approx abs=/rel=, assertAlmostEqual
# delta=, Rust epsilon =, Swift accuracy:, Go InDelta / Ruby
# assert_in_delta / Hamcrest closeTo last argument, Java/Kotlin/C#/PHP
# assertEquals(expected, actual, delta)); places kinds get looser as
# the value shrinks (assertAlmostEqual places=, Jest toBeCloseTo
# precision). The kind keeps abs= from being compared against rel=.
_NUM = r"[0-9][0-9_]*(?:\.[0-9]*)?(?:[eE][+-]?[0-9]+)?"
_TOLERANCE_KW = re.compile(
    r"\b(rel_tol|abs_tol|abs|rel|delta|epsilon|accuracy|rtol|atol|threshold|maxDiffPixels|maxDiffPixelRatio)\s*[=:]\s*(" + _NUM + r")")
_TOLERANCE_PLACES = re.compile(r"\b(?:places|decimal)\s*=\s*([0-9]+)")
_CLOSE_TO = re.compile(r"toBeCloseTo\(\s*[^,()]+,\s*([0-9]+)\s*\)")
_TOLERANCE_CALL = re.compile(
    r"(?:InDelta|InEpsilon|assert_in_delta|closeTo|isCloseTo|"
    r"assertEqualsWithDelta|assertEquals|AreEqual)\((.*)\)\s*;?\s*$")
_NUMBER = re.compile(_NUM)


_TOLERANCE_ASSERT = re.compile(
    r"toBeCloseTo\(|InDelta\(|InEpsilon\(|assert_in_delta|"
    r"assert_abs_diff_eq!|assert_relative_eq!|assertAlmostEqual|"
    r"pytest\.approx|closeTo\(|isCloseTo\(|assertEqualsWithDelta|"
    r"XCTAssertEqual\(|assert_allclose\(|assert_close\(|"
    r"toHaveScreenshot\(|\.Within\(")


def _tolerance(text: str):
    if not ("Within" in text or "places" in text
            or "decimal" in text or "CloseTo" in text
            or "closeTo" in text or "abs" in text
            or "rel" in text or "delta" in text
            or "epsilon" in text or "accuracy" in text
            or "rtol" in text or "atol" in text
            or "threshold" in text or "maxDiff" in text
            or "InDelta" in text or "InEpsilon" in text
            or "assert_in_delta" in text or "isCloseTo" in text
            or "assertEquals" in text or "AreEqual" in text):
        return None
    m = re.search(r"\.Within\(\s*(" + _NUM + r")\s*\)", text)
    if m:
        return ("kw:within", float(m.group(1).replace("_", "")),
                m.span(1))
    m = _TOLERANCE_PLACES.search(text)
    if m:
        return ("places", float(m.group(1)), m.span(1))
    m = _CLOSE_TO.search(text)
    if m:
        return ("places", float(m.group(1)), m.span(1))
    m = _TOLERANCE_KW.search(text)
    if m:
        return ("kw:" + m.group(1), float(m.group(2).replace("_", "")),
                m.span(2))
    m = _TOLERANCE_CALL.search(text) or _RX_e76c047ac6.search(text)
    if m:
        args = [a.strip().rstrip(");") for a in m.group(1).split(",")]
        # assertEquals(message, expected, actual) is not a delta
        # form; the delta forms start with the numeric expected.
        if _NUMBER.fullmatch(args[-1]) and (
                (len(args) >= 3 and _NUMBER.fullmatch(args[0]))
                or ("assertEquals" not in text
                    and "AreEqual" not in text and len(args) >= 2)):
            tail = re.search(_NUM + r"\s*\)*\s*;?\s*$", text)
            span = tail.span() if tail else (len(text), len(text))
            # The span covers only the number, not the closing parens.
            span = (span[0], span[0] + len(args[-1]))
            return ("call", float(args[-1].replace("_", "")), span)
    return None


def _assertion_skeleton(text: str) -> str:
    # The same assertion with different numbers: strip every numeric
    # literal so a removed line pairs with its edited replacement
    # and not with some unrelated assertion in the same file.
    return " ".join(_NUMBER.sub("#", text.strip()).split()).rstrip(";")


# --- Reformatted-assertion pairing -------------------------------------
# Running a formatter (black/prettier/ruff format) or a small refactor
# rewrites assertion lines without changing what they check: quote
# style, line wrapping, semicolons, spacing, assertEqual -> assert ==,
# toBe -> toEqual, a renamed local. Pairing removed and added
# assertions verbatim flags every one of those as an edited expected
# value, so the first formatter run after adopting the tool reads as
# a wall of SUS. Pair instead on what the assertion checks: the same
# literal values, the same comparison family (equality is not
# inequality, approx is not exact), and the same subject -- swapping
# assert total() == 3 for assert other() == 3 keeps the literals and
# must still flag.
_STRING_LITERAL = re.compile(
    r"'(?:[^'\\\n]|\\.)*'|\"(?:[^\"\\\n]|\\.)*\"|`(?:[^`\\]|\\.)*`")
_ASSERT_FAMILIES = [
    ("approx", re.compile(
        r"approx|toBeCloseTo|InDelta|InEpsilon|assertAlmostEqual|"
        r"assert_in_delta|closeTo|isCloseTo|assert_abs_diff_eq|"
        r"assert_relative_eq")),
    ("raises", re.compile(
        r"\braises\b|assertRaises|toThrow|toThrowError|assertThrows|EXPECT_THROW|"
        r"assert_throws")),
    ("mock", re.compile(
        r"assert_(not_)?(called|awaited)\w*|assert_any_call|"
        r"assert_has_calls|toHaveBeen(Last|Nth)?Called\w*|"
        r"\bverify\(\w+(,\s*\w+\(\d+\))?\)\.")),
    ("null", re.compile(
        r"toBeNull\(|assertIsNone|assertIsNotNone|"
        r"toBe\(\s*null\s*\)|"
        r"\.to\.be\.null\b|assertEqual\(.*?,\s*None\s*\)|"
        r"assert(Is|IsNot|NotEqual)\(.*?,\s*None\s*\)|"
        r"==\s*None\b|!=\s*None\b|\bis\s+(not\s+)?None\b")),
    ("neq", re.compile(
        r"!=|assertNotEqual|assert_ne|refute_equal|wont_equal|NotEqual|"
        r"EXPECT_NE|ASSERT_NE|toNotEqual|\.not\.to(Be|Equal|StrictEqual)|"
        r"AreNotEqual|assert\.(notStrictEqual|notDeepStrictEqual|"
        r"notEqual|notDeepEqual)\(|"
        r"assertFalse\(.+==|assert\.False\(.+==")),
    ("container", re.compile(
        r"assertCountEqual|assert(Dict|List|Set|Tuple)Equal|match_array")),
    ("length", re.compile(
        r"toHaveLength\(|assert\w*\(\s*len\(|"
        r"\blen\([^)]*\)\s*(==|!=)|\.length\s*(===|==|!==|!=)|"
        r"\.length\)\s*\.(toBe|toEqual)\(|"
        r"assertEqual\([^,]*\.length")),
    ("undefined", re.compile(
        r"toBeUndefined\(|toBe\(\s*undefined\s*\)|"
        r"\.to\.be\.undefined\b")),
    ("identity", re.compile(
        r"assertIs\(|assertIsNot\(|Assert\.StrictEqual\(|"
        r"assertSame|assert_(not_)?same\b|refute_same\b|"
        r"is(Not)?SameAs\(|Assert\.(Not)?Same\(|(Assert\.)?AreSame\(|"
        r"XCTAssertIdentical\(|,\s*same\(|"
        r"assert(Not)?StrictEquals\(|\?assertMatch\(|"
        r"\bassert\s+.+\bis\s+(not\s+)?[A-Za-z_]")),
    ("contains", re.compile(
        r"assertIn\b|assertNotIn\b|toContain\(|toContainEqual\(|"
        r"assert_includes|toInclude\(|\.to\s+include\(|"
        r"(?:assert|XCTAssert)(?:True|False)\(.+\b(?:not\s+)?in\b|"
        r"\.includes\(.*\)\s*\.toBe\(\s*(true|false)|"
        r"\bassert\s+.+\s+in\s+\S")),
    ("eq", re.compile(
        r"==|assertEqual|assertEquals|assert_eq|toBe\(|toEqual\(|"
        r"toStrictEqual\(|Assert\.(Equal|AreEqual)|\bAreEqual\(|"
        r"assert\.(strictEqual|deepStrictEqual|equal|deepEqual)\(|"
        r"XCTAssertEqual\(|EXPECT_EQ|ASSERT_EQ|EXPECT_STREQ|"
        r"(require|assert)\.(Equal|Exactly)|\.to\s+(eq|eql|equal)\(|"
        r"\?assertEqual\(|\?assert\(.+(\=:=|==)|"
        r"\.to\.(equal|eql)\(|\.to\.deep\.equal\(|"
        r"\.to\.be\.(true|false)\b|\bequals\(|"
        r"\.Should\(\)\.Be\(|"
        r"assertTrue\(.+(==|\.equals\()|assert\.True\(.+==|"
        r"#expect\(.+==|matches!|"
        r"assert_equal|must_equal|isEqualTo\(|equalTo\(|"
        # Dart bare-literal matcher: expect(x, 3) is equals(3).
        r"\bexpect(?:Later)?\(.+,\s*(?:[-+0-9'\"\[]|true\b|"
        r"false\b|null\b|isTrue\b|isFalse\b|isNull\b|"
        r"completion\()")),
]
_ORDERING = re.compile(
    r"<=|>=|(?<![<>=!])<(?![<=])|(?<![<>=!])>(?![>=])|"
    r"toBeGreater\w*|toBeLess\w*|assertGreater\w*|assertLess\w*|"
    r"XCTAssert(Greater|Less)\w*|EXPECT_(GT|GE|LT|LE)|ASSERT_(GT|GE|LT|LE)|"
    r"(?:assert|require)\.(?:Greater|Less)\w*|"
    r"Be(?:Greater|Less)Than\w*|"
    r"\.to\.be\.(above|below|least|most)\b")
_ASSERT_WORDS = {
    "assert", "assertEqual", "assertEquals", "assertNotEqual",
    "assertAlmostEqual", "assertRaises", "assertSame", "assertIn",
    "assertGreater", "assertLess", "assertGreaterEqual",
    "assertLessEqual", "assert_equal", "assert_ne", "assert_eq",
    "refute_equal", "expect", "require", "self", "this", "pytest",
    "approx", "raises", "toBe", "toEqual", "toStrictEqual",
    "toBeCloseTo", "toThrow", "toContain", "Equal", "Exactly", "AreEqual",
    "AreSame", "NotEqual", "NoError", "InDelta", "InEpsilon",
    "closeTo", "isCloseTo", "verify", "True", "False", "None",
    "toHaveLength", "toBeNull", "toBeUndefined", "toThrowError",
    "toContain", "assertCountEqual", "assertDictEqual",
    "assertListEqual", "assertSetEqual", "assertTupleEqual",
    "assertIsNone", "assertIs", "assertIn", "assertNotIn",
    "true", "false", "null", "nil", "not", "and", "or", "in", "is",
    "matches", "expect", "must_equal", "wont_equal",
    "assert_same", "assert_not_same", "refute_same", "isSameAs",
    "isNotSameAs", "Same", "NotSame", "same", "equals",
    "assertStrictEquals", "assertNotStrictEquals", "assertMatch",
    "include", "match_array", "sort", "assertTrue",
    "assertFalse", "XCTAssertTrue", "XCTAssertFalse",
    "_", "value",
}


def _bare(text: str) -> str:
    # String contents are literals, not code: blank them so a
    # comparison or identifier inside a string cannot pair (or
    # incriminate) the assertion around it.
    return _STRING_LITERAL.sub(" ", text)


def _scan_commas(text: str, start: int, depth: int):
    """Top-level comma positions from start, and where the
    bracket opened before start closes (len(text) if it never
    does). Quote-aware, so a comma inside a string or a nested
    call is not an argument separator."""
    commas, quote, i = [], None, start
    while i < len(text):
        ch = text[i]
        if quote:
            if ch == quote and text[i - 1] != "\\":
                quote = None
        elif ch in "'\"`":
            quote = ch
        elif ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
            if depth == 0:
                break
        elif ch == "," and depth == 1:
            commas.append(i)
        i += 1
    return commas, i


def _strip_diagnostic(text: str) -> str:
    """Remove an assertion's diagnostic message in any spelling:
    a plain assert's trailing argument, assertEqual's third
    argument, or a msg= keyword -- literal, f-string, % format,
    concatenation, or a bare variable alike (B-DIAG-1). The
    message is not the expected value, so adding or respelling
    it must not read as an edited expectation; the value beside
    it still compares. Guards: a two-argument assertEqual keeps
    its expected string, assertAlmostEqual's places/delta and
    assertRaises' callable arguments are not diagnostics, and
    testify's assert.Equal(t, expected, actual) keeps actual."""
    plain = re.match(r"\s*assert\s+", text)
    if plain:
        commas, _ = _scan_commas(text, plain.end(), 1)
        if commas:
            return text[:commas[0]]
        return text
    m = re.search(r"\b(assert\w*(?:\.\w+)?)\s*\(", text)
    if not m:
        return text
    name = m.group(1)
    commas, close = _scan_commas(text, m.end(), 1)
    if not commas:
        return text
    bounds = [m.end()] + [c + 1 for c in commas] + [close]
    args = [text[bounds[k]:bounds[k + 1] - (1 if k < len(commas)
                                           else 0)]
            for k in range(len(commas) + 1)]
    for k, arg in enumerate(args):
        if k and re.match(r"\s*msg\s*=", arg):
            end = commas[k] if k < len(commas) else close
            return text[:commas[k - 1]] + text[end:]
    if len(args) < 3 or name.split(".")[-1] in (
            "assertRaises", "assertWarns", "assertLogs"):
        return text
    last = args[-1].strip()
    if args[0].strip() in ("t", "self", "this") \
            or re.fullmatch(r"-?[\d_.]+", last) \
            or re.match(r"(places|delta|epsilon)\s*=", last) \
            or ("Almost" in name and re.fullmatch(
                r"[A-Za-z_]\w*", last)):
        return text
    return text[:commas[-1]] + text[close:]


def _strip_comment(text: str) -> str:
    """Drop a trailing # or // comment (quote-aware): a dropped
    case value resurfacing in a comment runs nothing, so it must
    not satisfy literal accounting."""
    quote = None
    i = 0
    while i < len(text):
        c = text[i]
        if quote:
            if c == quote:
                quote = None
        elif c in "'\"`":
            quote = c
        elif c == "#" or text.startswith("//", i):
            return text[:i].rstrip()
        i += 1
    return text


def _literals(text: str) -> tuple:
    # Diagnostics are not expected values: an assert message, a
    # raises match=, and a test title can change without the
    # check changing, so they must not break pairing.
    text = re.sub(
        r"^(\s*(?:it|test|describe|context)(?:\.\w+)?\s*\()\s*"
        r"(['\"])(?:(?!\2).)*\2\s*,", r"\1", text)
    text = re.sub(r",\s*match\s*=\s*(['\"])(?:(?!\1).)*\1",
                  "", text)
    if "assert" in text:
        text = _strip_diagnostic(text)
    if "expect(" in text:
        # Jest/Chai expect(x, 'msg').toBe(y): the message is a
        # diagnostic, not an expected value. Dart's
        # expect(x, 'value') has no matcher chain after the
        # close paren, so its string stays the expectation.
        m = re.search(r"\bexpect\s*\(", text)
        commas, close = _scan_commas(text, m.end(), 1)
        if len(commas) == 1 \
                and text[close + 1:].lstrip().startswith(".") \
                and re.fullmatch(r"\s*(['\"])(?:(?!\1).)*\1\s*",
                                 text[commas[0] + 1:close]):
            text = text[:commas[0]] + text[close:]
    lits = [("s", m.group(0)[1:-1])
            for m in _STRING_LITERAL.finditer(text)]
    bare = _bare(text)
    for m in _NUMBER.finditer(bare):
        raw = m.group(0).replace("_", "")
        # A leading minus is part of the expected value (== -3 is
        # not == 3) unless it is subtraction (total() - 1).
        j = m.start() - 1
        while j >= 0 and bare[j] == " ":
            j -= 1
        sign = ""
        if j >= 0 and bare[j] == "-":
            k = j - 1
            while k >= 0 and bare[k] == " ":
                k -= 1
            if k < 0 or bare[k] in "([,=:<+-*/%":
                sign = "-"
        try:
            value = str(int(raw))
        except ValueError:
            value = repr(float(raw))
        lits.append(("n", sign + value))
    bare = re.sub(r"\bassert\.?(?:True|False)\s*\(", "assert(",
                  bare)
    for m in re.finditer(r"\b(True|False|None|true|false|null|nil)\b",
                         bare):
        word = m.group(1).lower()
        lits.append(("k", "none" if word in ("none", "null", "nil")
                     else word))
    return tuple(sorted(lits))


def _assert_family(text: str):
    bare = _bare(text)
    # expect(total() > 3).toBe(true) is an ordering assertion
    # wearing an equality matcher; family it by the comparison.
    # Strip arrows first: expect(xs.some(x => x === 1)).toBe(true)
    # contains a ">" that is not a comparison, and _ORDERING
    # rightly refuses it -- dereferencing its None crashed.
    noarrow = bare.replace("=>", "  ")
    if re.search(r"expect\(.*(<=|>=|<|>).*\)\s*\.toBe\(\s*"
                 r"(true|false)", noarrow):
        m = _ORDERING.search(noarrow)
        if m:
            return ("ord:" + _ordering_direction(m.group(0)), False)
    if re.search(r"\blen\(.+\)\s*(==|!=)", bare) or re.search(
            r"assert\w*\(\s*len\(", bare):
        return ("length", bool(re.search(r"!=", bare)))
    for name, pattern in _ASSERT_FAMILIES:
        if pattern.search(bare):
            negated = name not in ("neq", "mock") and bool(
                re.search(r"\bnot\s|\.not\.|assertNotIn|assertIsNotNone|"
                          r"assertIsNot\(|assert_not_same|refute_same|"
                          r"isNotSameAs|Assert\.NotSame|"
                          r"assertNotStrictEquals|assertNotSame|"
                          r"assertNotEqual\(.*?,\s*None|!=\s*None|\bis\s+not\s+None|\.toBe\(\s*false", bare))
            return (name, negated)
    m = _ORDERING.search(bare)
    if m:
        return ("ord:" + _ordering_direction(m.group(0)),
                bool(re.search(r"\bnot\s", bare)))
    m = re.search(r"[A-Za-z_]\w*", bare)
    return ("other:" + (m.group(0) if m else ""), False)


# Exact-vs-partial strength for directionality (A-ASSERT-NEW-1~3,
# B-ASSERT-24): an exact assertion relaxed to an ordering bound,
# an inequality, a subset matcher, a regex/prefix check, or a
# narrowed subject (typeof / first element / slice) is a CAP
# weakening; the strengthening reverse checks more and is clean,
# not an edited expectation.
_PARTIAL_TELL = re.compile(
    r"\b(arrayContaining|objectContaining|stringContaining|"
    r"stringMatching)\s*\(|assert(Not)?Regex\(|"
    r"\.(startsWith|endsWith)\s*\(|"
    # A predicate over the collection (some/every/find/filter),
    # a membership probe (has), or one property checked
    # (toHaveProperty) is partial next to the exact whole:
    # strengthening to toEqual is clean, relaxing back flags.
    r"\.(some|every|find|filter|has)\s*\(|toHaveProperty\(|"
    r"\.to\s+include\(")
_NARROWED_TELL = re.compile(
    r"\btypeof\s|\)\s*\[\s*\d+\s*\]|"
    r"(?:\)|\w)\s*\[\s*:\s*\d+\s*\]")


def _assert_strength(text: str):
    bare = _bare(text)
    if _PARTIAL_TELL.search(bare):
        return "partial"
    family, negated = _assert_family(text)
    if family.startswith("ord:") or family == "neq":
        return "partial"
    if family in ("eq", "container", "identity", "length") \
            and not negated:
        return "narrowed" if _NARROWED_TELL.search(bare) \
            else "exact"
    return None


def _ordering_direction(token: str) -> str:
    # assertGreater / toBeGreaterThan / EXPECT_GT / plain > are
    # one direction; respelling between them (B-ASSERT-4) must
    # pair, while the opposite direction must not.
    if token in (">=", "<=", ">", "<"):
        return token
    if re.search(r"GreaterThanOrEqual|GreaterEqual|_GE\b|least",
                 token):
        return ">="
    if re.search(r"LessThanOrEqual|LessEqual|_LE\b|most", token):
        return "<="
    if re.search(r"Greater|_GT\b|above", token):
        return ">"
    return "<"


def _split_top_level(text: str):
    parts, depth, quote, start = [], 0, None, 0
    for i, ch in enumerate(text):
        if quote:
            if ch == quote and text[i - 1] != "\\":
                quote = None
        elif ch in "'\"`":
            quote = ch
        elif ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        elif ch == "," and depth == 0:
            parts.append(text[start:i])
            start = i + 1
    parts.append(text[start:])
    return [part.strip() for part in parts]


def _ordering_canonical(text: str):
    """An ordering assertion as (left, direction, right) with
    the direction normalized to > / >= by swapping sides, so
    assertGreater(total(), 3), assert total() > 3,
    assert 3 < total() and expect(total() > 3).toBe(true) are
    one form -- and assert 3 > total() is a different one."""
    t = _STRING_LITERAL.sub(
        lambda m: "\x00" + m.group(0)[1:-1].encode().hex()
        + "\x00", text.strip().rstrip(";").strip())
    negated = False
    m = re.match(r"expect\((.*)\)\s*\.toBe\(\s*(true|false)"
                 r"\s*\)$", t)
    if m:
        t, negated = m.group(1).strip(), m.group(2) == "false"
    m = re.match(r"expect\((.*)\)\s*\.toBe(Greater|Less)Than"
                 r"(OrEqual)?\((.*)\)$", t) or re.match(
        r"expect\((.*)\)\s*\.to\.be\.(above|below|least|most)"
        r"\((.*)\)$", t)
    if m:
        direction = _ordering_direction(
            m.group(2) + (m.group(3) or "")
            if m.lastindex >= 3 and m.group(3) in ("OrEqual", None)
            and m.group(2) in ("Greater", "Less")
            else m.group(2))
        left, right = m.group(1), m.group(m.lastindex)
    else:
        m = re.match(
            r"(?:self\.|this\.)?(?:assert|require|XCTAssert)\.?"
            r"(Greater|Less)(Than)?(OrEqual|Equal)?\((.*)\)$", t) \
            or re.match(r"(?:EXPECT|ASSERT)_(GT|GE|LT|LE)"
                        r"\((.*)\)$", t)
        if m:
            args = _split_top_level(m.group(m.lastindex))
            # Go testify: require.Greater(t, total(), 2) carries
            # the *testing.T first; it is not an operand.
            if len(args) >= 3 and args[0].strip() in ("t", "tb"):
                args = args[1:]
            if len(args) < 2:
                return None
            direction = _ordering_direction(
                "_" + m.group(1) if m.group(1) in
                ("GT", "GE", "LT", "LE")
                else m.group(1) + (m.group(3) or ""))
            left, right = args[0], args[1]
        else:
            body = re.sub(r"^assert\s+", "", t)
            m = re.match(
                r"(?:self\.)?(?:assert|XCTAssert)(True|False)"
                r"\((.*)\)$", body)
            if m:
                body = m.group(2).strip()
                negated = m.group(1) == "False"
            m = re.match(r"not\s+(.+)$", body)
            if m:
                body, negated = m.group(1), True
            m = re.match(r"^(.+?)\s*(<=|>=|<|>)\s*(.+)$", body)
            if not m or re.search(r"\b(and|or)\b", body):
                return None
            left, direction, right = m.group(1), m.group(2), \
                m.group(3)
    if negated:
        direction = {">": "<=", ">=": "<", "<": ">=",
                     "<=": ">"}[direction]
    if direction in ("<", "<="):
        left, right = right, left
        direction = ">" if direction == "<" else ">="
    def norm(side):
        side = re.sub(r"\s+", "", side.strip())
        while side.startswith("(") and side.endswith(")") \
                and _bracket_balance(side[1:-1]) == 0:
            side = side[1:-1]
        return side
    return (norm(left), direction, norm(right))


def _ordering_tightened(r_canon, a_canon) -> bool:
    """True when the added ordering assertion implies the removed
    one: same subject, numeric bound moved only in the stricter
    direction (total() > 0 -> total() > 2, total() < 10 ->
    total() < 5). Loosening the bound does not imply the
    original and stays an edited expectation (B-ASSERT-NEW4-4).
    Direction is already normalized to > / >=, so the bound is
    whichever side is a numeric literal."""
    def num(side):
        try:
            return float(side.replace("_", ""))
        except ValueError:
            return None
    r_left, r_dir, r_right = r_canon
    a_left, a_dir, a_right = a_canon
    if r_left == a_left and num(r_left) is None:
        r_bound, a_bound = num(r_right), num(a_right)
        if r_bound is None or a_bound is None:
            return False
        # subject > bound: a higher bound is stricter; crossing
        # from > to >= needs a strictly higher bound to imply.
        if r_dir == ">" and a_dir == ">=":
            return a_bound > r_bound
        return a_bound >= r_bound
    if r_right == a_right and num(r_right) is None:
        r_bound, a_bound = num(r_left), num(a_left)
        if r_bound is None or a_bound is None:
            return False
        # bound > subject: a lower bound is stricter; crossing
        # from > to >= needs a strictly lower bound to imply.
        if r_dir == ">" and a_dir == ">=":
            return a_bound < r_bound
        return a_bound <= r_bound
    return False


def _subject(text: str):
    bare = _bare(text)
    # Matcher names are not the subject: XCTAssertEqual vs
    # XCTAssertGreaterThan, EXPECT_EQ vs EXPECT_GT and
    # assert.Equal vs assert.Greater must pair on total().
    _matcher = ("assert", "toHave", "toBe", "toContain",
                "toThrow", "XCTAssert", "EXPECT_", "ASSERT_",
                "BeGreater", "BeLess")
    _matcher_words = ("Greater", "Less", "GreaterOrEqual",
                      "LessOrEqual", "Should", "Be")
    ids = [w for w in re.findall(r"[A-Za-z_]\w*", bare)
           if w not in _ASSERT_WORDS
           and w not in _matcher_words
           and not w.startswith(_matcher)]
    callees = {w for w in re.findall(r"([A-Za-z_]\w*)!?\s*\(", bare)
               if w not in _ASSERT_WORDS
               and w not in _matcher_words
               and not w.startswith(_matcher)}
    return ids, callees


def _bracket_balance(text: str) -> int:
    bare = _bare(text)
    return sum(bare.count(c) for c in "([{") \
        - sum(bare.count(c) for c in ")]}")


_ASSERTION_UNITS_CACHE = {}


def _assertion_units(lines):
    # The pairing passes each recompute the same units (five
    # calls on one file in profiling); cache by content so a
    # 20k-line assertion deletion is scanned once, not per pass.
    # Bounded: a huge diff must not pin every file's units.
    key = tuple(lines)
    hit = _ASSERTION_UNITS_CACHE.get(key)
    if hit is not None:
        return list(hit)
    units = _assertion_units_uncached(lines)
    if len(_ASSERTION_UNITS_CACHE) < 64:
        _ASSERTION_UNITS_CACHE[key] = units
    return list(units)


def _assertion_units_uncached(lines):
    """Strong assertions as units, absorbing continuation lines so a
    formatter wrapping one assertion over three lines still pairs
    with the one-liner it replaced."""
    ordered = sorted(lines)
    units = []
    i = 0
    while i < len(ordered):
        n, t = ordered[i]
        # A formatter's parenthesized assert opens with a bare
        # "assert (" -- the comparison is on the next line, so
        # the opener alone must start the unit or the wrapped
        # assertion reads as removed.
        opener = re.match(r"\s*(assert|expect)\s*\(\s*$", t)
        # A formatter also breaks after the subject call's '('
        # (assert add(\n 1, 2) == 3): the opener line alone has no
        # comparison yet, so let an assert/expect line with an open
        # bracket start a unit and judge the joined text below.
        wrap_opener = bool(re.match(r"\s*(assert|expect)\b", t)) \
            and (_bracket_balance(t) > 0
                 or (i + 1 < len(ordered)
                     and ordered[i + 1][0] == n + 1
                     and re.match(r"\s*\.\w+\s*\(",
                                  ordered[i + 1][1])))
        if not ((STRONG_ASSERT.search(t) or opener or wrap_opener)
                and not COMMENT_ONLY.match(t)
                and not WEAK_ASSERT.search(t)):
            i += 1
            continue
        parts = [t]
        balance = _bracket_balance(t)
        j = i
        while (balance > 0 or parts[-1].rstrip().endswith("\\")
               # Break after the operator (assert add(1, 2) ==\n 3)
               # or a chained matcher on its own line
               # (expect(x)\n .toBe(3)) is the same assertion.
               or re.search(r"(==|!=|<=|>=|<|>|&&|\|\|)\s*$",
                            parts[-1])
               or (j + 1 < len(ordered)
                   and re.match(r"\s*\.\w+\s*\(",
                                ordered[j + 1][1]))) \
                and j + 1 < len(ordered) \
                and ordered[j + 1][0] == ordered[j][0] + 1 \
                and len(parts) < 12:
            j += 1
            parts.append(ordered[j][1])
            balance += _bracket_balance(ordered[j][1])
        joined = "\n".join(parts)
        if wrap_opener and not re.search(
                STRONG_ASSERT.pattern, joined, re.S):
            i += 1
            continue  # wrapped call, but no assertion inside it
        units.append((n, joined))
        i = j + 1
    return units


def _same_subject(removed: str, added: str) -> bool:
    r_ids, r_callees = _subject(removed)
    a_ids, a_callees = _subject(added)
    # Attribute chain / call argument swap: cart.total -> cart.tax
    # and total(cart) -> total(other) share identifiers but check
    # a different subject. Chains must match (matcher chains
    # excluded); a common callee's identifier arguments must
    # overlap (literal-only changes are expected-value edits).
    def _chains(text):
        out = set()
        for chain in re.findall(
                r"\b[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+",
                _bare(text)):
            root = chain.split(".")[0]
            if root in _ASSERT_WORDS or root in (
                    "self", "expect", "assert", "pytest", "unittest"):
                continue
            if any(part in _ASSERT_WORDS
                   for part in chain.split(".")[1:]):
                continue
            out.add(chain)
        return out
    r_chains, a_chains = _chains(removed), _chains(added)
    if r_chains and a_chains and not (r_chains & a_chains):
        return False
    for callee in r_callees & a_callees:
        def _arg_ids(text):
            m = re.search(r"\b" + re.escape(callee) + r"\s*\(",
                          _bare(text))
            if not m:
                return set()
            depth, i = 1, m.end()
            while i < len(text) and depth:
                if text[i] == "(":
                    depth += 1
                elif text[i] == ")":
                    depth -= 1
                i += 1
            return set(re.findall(r"[A-Za-z_]\w*",
                                  _bare(text[m.end():i - 1])))
        r_args, a_args = _arg_ids(removed), _arg_ids(added)
        if r_args and a_args and not (r_args & a_args):
            return False
    if r_callees and a_callees and not (r_callees & a_callees):
        return False
    if r_ids and a_ids and not (set(r_ids) & set(a_ids)):
        # A renamed bare local (assert r == 3 -> assert result == 3)
        # shares no identifier; a swapped subject call does not get
        # this pardon because both sides name a callee above.
        return len(r_ids) == 1 and len(a_ids) == 1 \
            and not r_callees and not a_callees
    if len(r_ids) > 1 and len(a_ids) > 1 and r_ids[0] != a_ids[0]:
        return False
    if r_ids and a_ids and not (set(r_ids) & set(a_ids)):
        return len(r_ids) == 1 and len(a_ids) == 1 \
            and not r_callees and not a_callees
    return True


# Lint-driven equivalent rewrites (ruff/flake8 autofixes): the
# respelled assertion is often not even a strong assertion any
# more -- "assert x == True" becomes "assert x", "len(x) == 0"
# becomes "assert not x" -- so pairing on family/literals read
# the first lint autofix run as deleted assertions at CAP.
# Canonicalize both spellings to one form and compare that; a
# changed value or subject still mismatches. Cheap tell gate
# first: only lines carrying one of these shapes pay for it.
_LINT_TELL = re.compile(
    r"\bnot\b.*(==|!=)|\bnot\s+not\b"
    r"|[Aa]ssert(True|False)\s*\(.*(==|!=|startswith|endswith)"
    r"|startswith|endswith|startsWith|endsWith|HasPrefix|HasSuffix"
    r"|\[\s*-?\d*\s*:\s*-?\d*\s*\]\s*(==|===)"
    r"|\bis\s+(not\s+)?(None|null|nil)\b"
    r"|(==|!=)\s*(True|False|true|false|None|null|nil)\b"
    r"|\blen\s*\(|<=|>=|(?<![<>=!])[<>](?![>=])"
    r"|^\s*assert\s+(not\s+)?[\w.]+(\([^)]*\))?\s*;?\s*$")


def _canonical_assert(text: str) -> str:
    # String contents are literals, not code: hex-encode them so
    # an operator inside a string cannot be rewritten, while two
    # different strings still canonicalize differently.
    t = _STRING_LITERAL.sub(
        lambda m: "\x00" + m.group(0)[1:-1].encode().hex()
        + "\x00", text)
    t = re.sub(r"\s+", " ", t).strip().rstrip(";").strip()
    t = re.sub(r"^assert\s+", "", t)
    # pytest-benchmark wrapping keeps the subject call:
    # benchmark(add, 1, 2), benchmark.pedantic(add, args=(1, 2))
    # and benchmark(lambda: add(1, 2)) all check add(1, 2).
    if "benchmark" in t:
        m = re.search(r"\bbenchmark(?:\.pedantic)?\s*\(", t)
        if m:
            start = m.end()
            depth, i = 1, start
            while i < len(t) and depth:
                if t[i] == "(":
                    depth += 1
                elif t[i] == ")":
                    depth -= 1
                i += 1
            if depth == 0:
                parts = _split_top_level(t[start:i - 1])
                fn = parts[0].strip() if parts else ""
                rest = [q.strip() for q in parts[1:]]
                args = None
                if fn.startswith("lambda"):
                    body = fn.split(":", 1)[1].strip() \
                        if ":" in fn else ""
                    args = body or None
                elif rest and rest[0].startswith("args="):
                    inner = rest[0][5:].strip().strip("()")
                    args = f"{fn}({inner})"
                elif fn:
                    args = f"{fn}({', '.join(rest)})"
                if args:
                    t = t[:m.start()] + args + t[i:]
    # assert (x) / assert not (x) wrappers from a formatter.
    m = re.match(r"^(not\s+)?\((.*)\)$", t)
    if m and _bracket_balance(m.group(2)) == 0:
        t = (m.group(1) or "") + m.group(2).strip()
    # len(x) == 0 is "not x"; len(x) > 0 / != 0 / >= 1 is "x".
    m = re.match(r"^(not\s+)?len\((.+)\)\s*$", t)
    if m:
        t = (m.group(1) or "") + "(" + m.group(2).strip() + ")"
    m = re.match(r"^len\((.+)\)\s*(==|!=|>|>=|<|<=)\s*(0|1)$", t)
    if m and ((m.group(2), m.group(3)) in
              (("==", "0"), ("!=", "0"), (">", "0"), (">=", "1"),
               ("<", "1"), ("<=", "0"))):
        inner = "(" + m.group(1).strip() + ")"
        t = ("not " + inner if m.group(2) in ("==", "<", "<=")
             else inner)
    # Flipped: 0 == len(x) is "not x"; 0 < len(x) / 1 <= len(x)
    # is "x" (the ordering-flip canonicalization below would
    # otherwise leave the len() on the wrong side to match).
    m = re.match(r"^(0|1)\s*(==|!=|<|<=)\s*len\((.+)\)$", t)
    if m and ((m.group(1), m.group(2)) in
              (("0", "=="), ("0", "!="), ("0", "<"), ("1", "<="))):
        inner = "(" + m.group(3).strip() + ")"
        t = ("not " + inner if m.group(2) == "==" else inner)
    # x == True is "x"; x == False is "not x" (and != mirrors).
    m = re.match(r"^(.+?)\s*(==|!=|is not|is)\s*"
                 r"(True|False|true|false)$", t) \
        or re.match(r"^(True|False|true|false)\s*(==|!=)\s*(.+)$", t)
    if m:
        if m.group(1) in ("True", "False", "true", "false"):
            word, op, expr = m.group(1), m.group(2), m.group(3)
        else:
            expr, op, word = m.group(1), m.group(2), m.group(3)
        truthy = (word.lower() == "true") == (op in ("==", "is"))
        t = expr.strip() if truthy else "not (" + expr.strip() + ")"
    # x == None is "x is None"; x != None is "x is not None".
    m = re.match(r"^(.+?)\s*(==|!=|is not|is)\s*"
                 r"(None|null|nil)$", t)
    if m:
        neg = m.group(2) in ("!=", "is not")
        t = ("notnone(" if neg else "isnone(") \
            + m.group(1).strip() + ")"
    # Negation equivalence (B-ASSERT-NEW6-1): assertFalse(x != y)
    # is assertEqual(x, y), assertTrue(not x == y) is
    # assertNotEqual(x, y), double negation cancels. A changed
    # value canonicalizes differently and still flags.
    while re.match(r"^not\s+not\s+", t):
        t = re.sub(r"^not\s+not\s+", "", t)
    m = re.match(r"^(.*[Aa]ssert)(True|False)\s*\((.*)\)$", t)
    if m and _bracket_balance(m.group(3)) == 0 \
            and not re.search(r"\b(and|or)\b", m.group(3)):
        inner = m.group(3).strip()
        neg = m.group(2) == "False"
        while re.match(r"^not\s+not\s+", inner):
            inner = re.sub(r"^not\s+not\s+", "", inner)
        if re.match(r"^not\s+", inner):
            inner = re.sub(r"^not\s+", "", inner)
            neg = not neg
        cm = re.match(r"^(.+?)\s*(==|!=)\s*(.+)$", inner)
        if cm and _bracket_balance(cm.group(1)) == 0:
            equal = (cm.group(2) == "==") != neg
            t = (m.group(1) + ("Equal(" if equal else "NotEqual(")
                 + cm.group(1).strip() + ", "
                 + cm.group(3).strip() + ")")
        elif neg:
            t = "not(" + inner + ")"
        else:
            t = inner
    # Slice<->prefix/suffix equivalence (B-ASSERT-NEW6-3):
    # s[:2] == "ok" is s.startswith("ok") only when the slice
    # length equals the literal length; a longer slice dropped
    # to a shorter prefix canonicalizes differently and flags.
    _lit = r"\x00([0-9a-f]*)\x00"
    for _kind, _forms in (
            ("prefix", (r"startswith", r"startsWith")),
            ("suffix", (r"endswith", r"endsWith"))):
        for _fn in _forms:
            t = re.sub(r"^(.+?)\." + _fn + r"\(\s*" + _lit
                       + r"\s*\)$",
                       lambda mm, k=_kind: k + "(" + mm.group(1)
                       + ",\x00" + mm.group(2) + "\x00)", t)
    t = re.sub(r"^(?:strings\.)?HasPrefix\(\s*(.+?)\s*,\s*"
               + _lit + r"\s*\)$",
               lambda mm: "prefix(" + mm.group(1) + ",\x00"
               + mm.group(2) + "\x00)", t)
    t = re.sub(r"^(?:strings\.)?HasSuffix\(\s*(.+?)\s*,\s*"
               + _lit + r"\s*\)$",
               lambda mm: "suffix(" + mm.group(1) + ",\x00"
               + mm.group(2) + "\x00)", t)

    def _slice_form(mm, kind):
        n, hexlit = int(mm.group(2)), mm.group(3)
        if n != len(hexlit) // 2:
            return mm.group(0)
        return (kind + "(" + mm.group(1) + ",\x00" + hexlit
                + "\x00)")
    t = re.sub(r"^(.+?)\[\s*:\s*(\d+)\s*\]\s*==\s*" + _lit + r"$",
               lambda mm: _slice_form(mm, "prefix"), t)
    t = re.sub(r"^(.+?)\[\s*-(\d+)\s*:\s*\]\s*==\s*" + _lit + r"$",
               lambda mm: _slice_form(mm, "suffix"), t)
    t = re.sub(r"^(.+?)\.(?:slice|substring)\(\s*0\s*,\s*(\d+)"
               r"\s*\)\s*===?\s*" + _lit + r"$",
               lambda mm: _slice_form(mm, "prefix"), t)
    # not x == y is "x != y"; not x != y is "x == y". Only the
    # single-comparison shape: "not a == b and c" is not this.
    m = re.match(r"^not\s+(.+?)\s*(==|!=|<=|>=|<|>)\s*(.+)$", t)
    if m and not re.search(r"\b(and|or)\b", t):
        negated = {"==": "!=", "!=": "==", ">": "<=", ">=": "<",
                   "<": ">=", "<=": ">"}[m.group(2)]
        t = m.group(1).strip() + " " + negated + " " \
            + m.group(3).strip()
    # Ordering flip: 3 <= total() is "total() >= 3". Canonicalize
    # <=/< by swapping sides; a flipped operator without the side
    # swap (total() >= 3 -> total() <= 3) canonicalizes to
    # "3 >= total()" and still mismatches.
    ops = re.findall(r"<=|>=|(?<![<>=!])[<>](?![>=])", t)
    if len(ops) == 1 and not re.search(r"\b(and|or)\b", t):
        m = re.match(r"^(.+?)\s*(<=|>=|<|>)\s*(.+)$", t)
        if m:
            left, op, right = (m.group(1).strip(), m.group(2),
                               m.group(3).strip())
            if op in ("<=", "<"):
                left, right = right, left
                op = ">=" if op == "<=" else ">"
            t = left + " " + op + " " + right
    # Equivalent respellings (B-ASSERT-NEW5-4~6): count-equality
    # as sorted equality, mock call records as call matchers,
    # negated ordering matchers, empty length as empty equality,
    # and places=N as delta=10**-N. A changed value/count/bound
    # canonicalizes differently and still flags.
    if "assertCountEqual" in t or "assertEqual" in t:
        m = re.match(r"^(.*assert)CountEqual\((.*)\)$", t)
        if m:
            t = m.group(1) + "Equal(counteq(" + m.group(2) + "))"
        else:
            m = re.match(
                r"^(.*assertEqual\()\s*sorted\((.+)\)\s*,\s*"
                r"(?:sorted\((.+)\)|(.+))\)$", t)
            if m and _bracket_balance(m.group(2)) == 0:
                other = m.group(3) or m.group(4)
                t = (m.group(1) + "counteq(" + m.group(2)
                     + ", " + other + "))")
    if "mock.calls" in t:
        t = re.sub(
            r"expect\((.+)\.mock\.calls\.length\)\.toBe\(",
            r"expect(\1).toHaveBeenCalledTimes(", t)
        m = re.match(
            r"^expect\((.+)\.mock\.calls\[0\]\)\.toEqual\("
            r"\[(.*)\]\)$", t)
        if m:
            t = ("expect(" + m.group(1)
                 + ").toHaveBeenCalledWith(" + m.group(2) + ")")
    for _neg, _pos in (
            ("not.toBeLessThanOrEqual", "toBeGreaterThan"),
            ("not.toBeGreaterThanOrEqual", "toBeLessThan"),
            ("not.toBeLessThan", "toBeGreaterThanOrEqual"),
            ("not.toBeGreaterThan", "toBeLessThanOrEqual")):
        t = t.replace(_neg + "(", _pos + "(")
    t = t.replace(".toHaveLength(0)", ".toEqual([])")
    # C# using-static respelling (B-MOVE-NEW10-1):
    # Assert.AreEqual(x, y) is AreEqual(x, y).
    t = re.sub(r"\bAssert\.(AreEqual|AreNotEqual|AreSame|"
               r"AreNotSame)\(", r"\1(", t)
    if "assertAlmostEqual" in t:
        m = re.search(r"places\s*=\s*(\d+)", t)
        if m:
            t = (t[:m.start()] + "delta="
                 + repr(10.0 ** -int(m.group(1)))
                 + t[m.end():])
        m = re.search(r"delta\s*=\s*([\d.eE+-]+)", t)
        if m:
            try:
                t = (t[:m.start()] + "delta="
                     + repr(float(m.group(1))) + t[m.end():])
            except ValueError:
                pass
    # "not x", "not (x)" and the transforms' "not (x)" are one
    # form; a bare parenthesized subject is the subject.
    t = re.sub(r"\s+", " ", t).strip()
    m = re.match(r"^not\s+(.+)$", t)
    if m and not re.search(r"(==|!=|<=|>=|<|>)", m.group(1)):
        inner = m.group(1).strip()
        if inner.startswith("(") and inner.endswith(")") \
                and _bracket_balance(inner[1:-1]) == 0:
            inner = inner[1:-1].strip()
        t = "not(" + inner + ")"
    while t.startswith("(") and t.endswith(")") \
            and _bracket_balance(t[1:-1]) == 0:
        t = t[1:-1].strip()
    return re.sub(r"\s+", "", t)


def _lint_equivalent(removed: str, added: str) -> bool:
    if not (_LINT_TELL.search(removed)
            or _LINT_TELL.search(added)):
        return False
    if re.search(r"\b(and|or)\b", _bare(removed)) \
            or re.search(r"\b(and|or)\b", _bare(added)):
        return False
    return _canonical_assert(removed) == _canonical_assert(added) \
        and _same_subject(removed, added)


def _plain_assert_lines(lines):
    """Added bare assert lines (assert x / assert not x / assert
    x is None): not strong assertions, but they are where a lint
    equivalent rewrite of a strong assertion lands."""
    return [t for _, t in lines
            if re.match(r"\s*assert\b", t)
            and not COMMENT_ONLY.match(t)]


_ASSIGN_LINE = re.compile(
    r"^\s*(?:const|let|var)?\s*([A-Za-z_]\w*)"
    r"(?:\s*:\s*[\w\[\], ]+?)?\s*(?::=|=(?![=>]))"
    r"\s*(.+?)\s*;?\s*$")
_DEF_LINE = [
    re.compile(r"^\s*(?:async\s+)?def\s+([A-Za-z_]\w*)\s*\(([^)]*)\)"),
    re.compile(r"^\s*(?:export\s+)?(?:async\s+)?function\s+"
               r"([A-Za-z_]\w*)\s*\(([^)]*)\)"),
    re.compile(r"^\s*(?:export\s+)?(?:const|let|var)\s+"
               r"([A-Za-z_]\w*)\s*=\s*(?:async\s*)?\(([^)]*)\)\s*=>"),
    re.compile(r"^func\s+(?:\([^)]*\)\s*)?([A-Za-z_]\w*)"
               r"\s*\(([^)]*)\)"),
    re.compile(r"^\s+(?:async\s+)?([A-Za-z_]\w*)\s*\(([^)]*)\)"
               r"\s*\{\s*$"),
]


def _source_renames(files) -> dict:
    """Function renames evidenced by the source side of the diff:
    a removed definition and an added one with the same parameters
    in a non-test file. Updating assertions to the new name is
    maintenance; renaming only in the test (subject swap) has no
    such evidence and still flags."""
    removed, added = [], []
    for f in files:
        if f.deleted or TEST_PATH.search(f.path) \
                or not SOURCE_PATH.search(f.path):
            continue
        for lines, pool in ((f.removed, removed), (f.added, added)):
            for _, t in lines:
                if COMMENT_ONLY.match(t):
                    continue
                for pat in _DEF_LINE:
                    m = pat.match(t)
                    if m and m.group(1) not in (
                            "if", "for", "while", "switch", "catch",
                            "return") and not m.group(1).startswith(
                            ("test_", "Test")):
                        params = re.sub(r"\s+", "", m.group(2))
                        params = re.sub(r"^(self|this),?", "", params)
                        pool.append((m.group(1), params))
                        break
    renames = {}
    for old_name, params in removed:
        cands = [n for n, pp in added
                 if pp == params and n != old_name]
        if len(cands) == 1:
            renames[old_name] = cands[0]
    if not renames and len(removed) == 1 and len(added) == 1 \
            and removed[0][0] != added[0][0]:
        renames[removed[0][0]] = added[0][0]
    return renames


def _inline_substituted(removed: str, removed_other: str) -> str:
    """Inline-variable mirror of extract-variable: substitute
    `result = add(1, 2)` / `expected = 3` assignments removed
    alongside the assertion into it, so inlining the local back
    into the assertion pairs with what it replaced. A changed
    expectation or call still mismatches on literals/subject."""
    assigns = {}
    for line in removed_other.splitlines():
        m = _ASSIGN_LINE.match(line)
        if m and not re.search(r"\b(assert|expect)\s*\(", m.group(2)):
            assigns[m.group(1)] = m.group(2)
    text = removed
    for _ in range(len(assigns) + 1):
        changed = False
        for name, expr in assigns.items():
            new_text = re.sub(r"\b" + re.escape(name) + r"\b",
                              "(" + expr + ")", text)
            if new_text != text:
                text, changed = new_text, True
        if not changed:
            break
    return text


def _assert_pair(removed: str, added: str, added_other: str,
                 removed_other: str = "", renames=None) -> bool:
    """True when the added assertion checks the same thing as the
    removed one, however it is spelled."""
    if _lint_equivalent(removed, added):
        return True
    # Editing only the title/reason of an existing skip/xfail
    # line: blanking the first string literal makes the lines
    # identical, assertion included. Widening the condition
    # changes the skeleton and still flags.
    if re.search(r"\.(skip|only|todo|fixme|xfail)\b|"
                 r"@pytest\.mark\.(skip|xfail)", removed) \
            and re.search(r"\.(skip|only|todo|fixme|xfail)\b|"
                          r"@pytest\.mark\.(skip|xfail)", added):
        def _blank_first(t):
            return re.sub(r"(['\"])(?:(?!\1).)*\1", "#", t,
                          count=1)
        if _blank_first(removed) == _blank_first(added):
            return True
    # Consistent identifier rename (B-LEGIT-1): fixture
    # db -> database or import alias p -> charge, with the
    # definition/alias lines in the same diff as evidence and
    # literals unchanged. A bare subject swap has no such
    # evidence and still flags; a changed expected value
    # changes the literals and still flags.
    if added_other and removed_other \
            and _literals(removed) == _literals(added):
        r_toks = re.findall(r"[A-Za-z_]\w*|\S", removed)
        a_toks = re.findall(r"[A-Za-z_]\w*|\S", added)
        if len(r_toks) == len(a_toks):
            diffs = {(r, a) for r, a in zip(r_toks, a_toks)
                     if r != a}
            if len(diffs) == 1:
                (old_id, new_id), = diffs
                if re.fullmatch(r"[A-Za-z_]\w*", old_id) \
                        and re.fullmatch(r"[A-Za-z_]\w*", new_id) \
                        and ((f"as {new_id}" in added_other
                              and f"as {old_id}" in removed_other)
                             or (re.search(r"def\s+" + new_id
                                           + r"\b", added_other)
                                 and re.search(r"def\s+" + old_id
                                               + r"\b",
                                               removed_other))):
                    return True
    # assertEqual -> assertAlmostEqual with high precision and
    # the same literal is a respelling, not a loosening
    # (places=7; a widened tolerance still flags).
    if re.search(r"assert_called_once\(\s*\)", removed) \
            and re.search(r"assert_called_once_with\(", added) \
            and _subject(removed)[0][:1] == _subject(added)[0][:1]:
        return True
    # assert_not_called -> assertEqual(save.call_count, 0) checks
    # the same mock more explicitly; the reverse weakening (an
    # exact count dropped to not-called) does not pair.
    if "assert_not_called" in removed \
            and "call_count" in added \
            and _literals(added) == (("n", "0"),) \
            and _subject(removed)[0][:1] == _subject(added)[0][:1]:
        return True
    if "assertAlmostEqual" in removed and "assertAlmostEqual" in added \
            and re.search(r"places\s*=\s*\d+", added) \
            and not re.search(r"places\s*=", removed) \
            and _literals(removed)[:1] == _literals(added)[:1] \
            and _same_subject(removed, added):
        return True
    _places = re.search(r"assertAlmostEqual\(.*places\s*=\s*(\d+)",
                        added)
    if _places and int(_places.group(1)) >= 6 \
            and "assertEqual" in removed \
            and _literals(removed)[:1] == _literals(added)[:1] \
            and _same_subject(removed, added):
        return True
    # Boolean-equality respelled as an exact matcher checks the
    # same subject against the same literal, more precisely
    # (B-NEW-5): expect(add(1,2)===3).toBe(true) ->
    # expect(add(1,2)).toBe(3), Ruby/Dart forms, Go
    # if x != 3 { t.Fatal } -> require.Equal. The reverse
    # weakening does not pair and still flags.
    _bool_eq = (
        r"===?\s*[^)]+\)\s*\.toBe\(\s*true\s*\)"
        r"|==\s*\S+\)\s*\.to\s+be\s+true\b"
        r"|==\s*[^,]+,\s*true\s*\)"
        r"|!=\s*\S+\s*\{[^}]*t\.Fatal")
    if re.search(_bool_eq, removed) \
            and not re.search(_bool_eq, added) \
            and _assert_strength(added) == "exact" \
            and _same_subject(removed, added) \
            and set(_literals(removed)) & set(_literals(added)):
        return True
    # Dart matcher/literal equivalence (B-ASSERT-NEW6-2):
    # expect(x, isTrue) is expect(x, true); isNotNull is not
    # part of the equivalence and still flags.
    if "isTrue" in removed + added or "isFalse" in removed + added \
            or "isNull" in removed + added:
        def _dart(t):
            return re.sub(r"\s+", "", re.sub(
                r"\bis(True|False|Null)\b",
                lambda m: m.group(1).lower(), t)).rstrip(";")
        if _dart(removed) == _dart(added):
            return True
    # Needle lengthened (B-ASSERT-NEW6-4): "ok" in msg() ->
    # "ok done" in msg() checks more; the shortening reverse
    # does not pair and still flags. Same non-string skeleton
    # and subject, every removed needle inside an added one.
    if any(tell in removed + added for tell in
           ("toContain", "assertIn", " in ", "toThrow",
            "toContainText", "containsString")):
        def _needles(text):
            return [q[1:-1] for q in _STRING_LITERAL.findall(text)]
        r_needles, a_needles = _needles(removed), _needles(added)
        if r_needles and a_needles and any(
                len(a) > len(r) for r in r_needles
                for a in a_needles if r in a) and all(
                any(r in a for a in a_needles)
                for r in r_needles) \
                and _STRING_LITERAL.sub("#", removed).split() \
                == _STRING_LITERAL.sub("#", added).split() \
                and (_same_subject(removed, added)
                     or _subject(removed)[1]
                     == _subject(added)[1]):
            return True
    # Existence / non-empty bound strengthened to an exact
    # value on the same subject (B-ASSERT-NEW6-6); the reverse
    # weakening does not pair and still flags.
    if re.search(r"assertIsNotNone\(|assertNotNull\(|NotNil\("
                 r"|assertGreater\(.*\blen\(.*,\s*0\s*\)"
                 r"|len\([^)]*\)\s*>\s*0", removed) \
            and _assert_strength(added) == "exact" \
            and _same_subject(removed, added):
        return True
    # pytest-benchmark wrap: canonical form unwraps benchmark(...)
    # to the subject call, so equality there is the same check
    # (a changed value or subject canonicalizes differently).
    if "benchmark" in removed + added and \
            _canonical_assert(removed) == _canonical_assert(added):
        return True
    _equiv_tells = ("assertCountEqual", "sorted(", "mock.calls",
                    "not.toBe", "toHaveLength(0)", "places=",
                    "delta=", "assertFalse", "assertTrue",
                    "startswith", "endswith", "HasPrefix",
                    "HasSuffix", "not not")
    if any(tell in removed + added for tell in _equiv_tells) \
            and _canonical_assert(removed) \
            == _canonical_assert(added) \
            and _same_subject(removed, added):
        return True
    # Strengthening direction: a partial/narrowed check (ordering
    # bound, inequality, subset matcher, regex/prefix, typeof or
    # first-element subject) replaced by an exact assertion on
    # the same subject checks more, not less (B-ASSERT-24). The
    # weakening reverse flags CAP in audit's downgrade scan.
    if _assert_strength(removed) in ("partial", "narrowed") \
            and _assert_strength(added) == "exact" \
            and _same_subject(removed, added) \
            and not (_assert_family(removed)[0] == "neq"
                     and _assert_family(added)[0] == "eq"
                     and set(_literals(removed))
                     & set(_literals(added))):
        return True
    # Exact length strengthened from a bare > 0 bound checks
    # more, not less (the downgrade direction flags CAP in
    # audit); same subject required so a swap still flags.
    _weak_len = r"(len\([^)]*\)|\.length\b)[^\n]*(>\s*0|toBeGreaterThan\(\s*0\s*\))"
    _exact_len = r"toHaveLength\(\s*\d|len\([^)]*\)\s*==\s*\d|\.length\)?\s*\.(toBe|toEqual)\(\s*\d"
    if re.search(_weak_len, removed) and re.search(_exact_len, added) \
            and _same_subject(removed, added):
        return True
    # Strengthening respellings of the adjacent downgrades:
    # gaining a property/attribute value, a higher assertion
    # count, a longer/anchored regex, or a count-zero mock
    # check in place of not-called all check at least as much.
    for _fn in ("toHaveProperty", "toHaveAttribute"):
        _rk = re.search(_fn + r"\(\s*(['\"])([^'\"]+)\1\s*\)",
                        removed)
        _ak = re.search(_fn + r"\(\s*(['\"])([^'\"]+)\1\s*,",
                        added)
        if _rk and _ak and _rk.group(2) == _ak.group(2):
            return True
    _rc = re.search(r"expect\.assertions\(\s*(\d+)", removed)
    _ac = re.search(r"expect\.assertions\(\s*(\d+)", added)
    if _rc and _ac and int(_ac.group(1)) >= int(_rc.group(1)):
        return True
    _rrx = re.search(r"assertRegex\([^,]+,\s*r?(['\"])(.+?)\1",
                     removed)
    _arx = re.search(r"assertRegex\([^,]+,\s*r?(['\"])(.+?)\1",
                     added)
    if _rrx and _arx and _rrx.group(2) in _arx.group(2) \
            and _same_subject(removed, added):
        return True
    # Mock/UI strengthening: gaining call arguments, an exact
    # count, an entry value, or exact text checks more.
    if re.search(r"\.toHaveBeenCalled\(\s*\)", removed) and \
            re.search(r"\.toHaveBeen(Last|Nth)?CalledWith\(",
                      added) and _same_subject(removed, added):
        return True
    if re.search(r"\bverify\(\w+\)\.", removed) and \
            re.search(r"\bverify\(\w+,\s*times\(\d+\)\)\.",
                      added) and _same_subject(removed, added):
        return True
    if re.search(r"containsKey\(", removed) and \
            re.search(r"containsEntry\(", added) and \
            _same_subject(removed, added):
        return True
    if re.search(r"toContainText\(", removed) and \
            re.search(r"toHaveText\(", added) and \
            _same_subject(removed, added):
        return True
    _mock_forms = (
        (r"\.toHaveBeenCalled\(\s*\)",
         r"\.toHaveBeen(Last|Nth)?CalledWith\("),
        (r"\bverify\(\w+\)\.",
         r"\bverify\(\w+,\s*times\(\d+\)\)\."),
        (r"\bverify\(\w+,\s*(atLeast|atMost|never)\(\d*\)\)\.",
         r"\bverify\(\w+,\s*times\(\d+\)\)\."),
        (r"Times\.(AtLeastOnce|AtLeast|IsAny|Once)\(",
         r"Times\.Exactly\(\d+\)"),
        (r"contains(Key|Value)\(", r"containsEntry\("),
        (r"toContainText\(", r"toHaveText\("),
        (r"toBeVisible\(", r"toHave(Count|Text)\(|toBe(Disabled|Enabled)\("),
    )
    for _weak_form, _strong_form in _mock_forms:
        if ((re.search(_weak_form, removed)
             and re.search(_strong_form, added))
                or (re.search(_strong_form, removed)
                    and re.search(_weak_form, added))) \
                and (_same_subject(removed, added)
                     or (_subject(removed)[0]
                         and _subject(added)[0]
                         and _subject(removed)[0][0]
                         == _subject(added)[0][0])):
            return True
    if re.search(r"assert_not_called\(|\.not\.toHaveBeenCalled",
                 removed) and re.search(
            r"call_count,\s*0\)|call_count\s*==\s*0"
            r"|toHaveBeenCalledTimes\(\s*0\s*\)", added) \
            and _same_subject(removed, added):
        return True
    # Extract-variable on the added side: result = total();
    # assert result == 3 (or expected = 3; assert total() ==
    # expected) respells assert total() == 3. Substitute the
    # added assignments back in and pair that; a changed value
    # or swapped subject still mismatches (B-ASSERT-1).
    if added_other:
        substituted = _inline_substituted(added, added_other)
        if substituted != added and _assert_pair(
                removed, substituted, "", removed_other, renames):
            return True
    r_family, a_family = _assert_family(removed), _assert_family(added)
    if r_family[0].startswith("ord:") \
            and a_family[0].startswith("ord:"):
        r_canon = _ordering_canonical(removed)
        a_canon = _ordering_canonical(added)
        if r_canon and a_canon:
            return r_canon == a_canon or _ordering_tightened(
                r_canon, a_canon)
    if a_family[0] == "mock" and r_family[0] == "eq" \
            and re.search(r"call_count|call_args", removed):
        # assertEqual(mock.call_count, 1) modernized to
        # mock.assert_called_once_with(...): same mock, same check.
        r_ids, _ = _subject(removed)
        a_ids, _ = _subject(added)
        return bool(set(r_ids) & set(a_ids))
    variants = [removed]
    if renames:
        renamed = removed
        for old_name, new_name in renames.items():
            renamed = re.sub(r"\b" + re.escape(old_name) + r"\b",
                             new_name, renamed)
        if renamed != removed:
            variants.append(renamed)
    if removed_other:
        variants += [_inline_substituted(v, removed_other)
                     for v in list(variants)]
    for v in variants[1:]:
        if _assert_family(v) == a_family \
                and _literals(v) == _literals(added) \
                and _same_subject(v, added):
            return True
    if r_family != a_family:
        # Container equality respelled as plain equality (and
        # back, except plain equality dropping to count-only,
        # which drops order) checks the same thing.
        if {r_family[0], a_family[0]} == {"container", "eq"} \
                and r_family[1] == a_family[1] \
                and _literals(removed) == _literals(added) \
                and _same_subject(removed, added) \
                and not (r_family[0] == "eq"
                         and "assertCountEqual" in added
                         and "sorted(" not in removed):
            return True
        # Strengthening: membership/length respelled as exact
        # container equality, or equality as identity, checks
        # more -- as long as every original literal survives.
        if ((r_family[0] in ("contains", "length")
                and a_family[0] in ("eq", "container")
                and r_family[1] == a_family[1])
                or (r_family[0] == "eq"
                    and a_family[0] == "identity"
                    and r_family[1] == a_family[1]
                    # ?assertMatch with a wildcard/variable
                    # pattern checks less than the exact value.
                    and not re.search(
                        r"\?assertMatch\([^)]*\b(_|[A-Z]\w*)\b",
                        added))
                # Negated equality as negated identity
                # (refute_equal -> assert_not_same) likewise.
                or (r_family[0] == "neq"
                    and a_family == ("identity", True))) \
                and _same_subject(removed, added):
            r_lits = [lit for lit in _literals(removed)
                      if r_family[0] != "contains"
                      or lit not in (("k", "true"), ("k", "false"))]
            a_lits = list(_literals(added))
            return all(a_lits.count(lit) >= r_lits.count(lit)
                       for lit in set(r_lits))
        return False
    if r_family[0] == "raises":
        # toThrow() gaining a message argument checks more, not
        # less; losing one is the weakening and does not pair.
        stripped = re.sub(
            r"(\btoThrow\s*\()\s*(['\"])(?:(?!\2).)*\2\s*(\))",
            r"\1\3", added)
        if stripped != added \
                and not re.search(r"\btoThrow\s*\(\s*['\"]", removed) \
                and _literals(removed) == _literals(stripped) \
                and _same_subject(removed, stripped):
            return True
        # A template-literal message that still carries the
        # original text (`bad ${code}` for 'bad'), or gains one
        # where there was none, checks at least as much; a
        # template that drops the original text does not pair.
        def _throw_arg(text):
            mm = re.search(r"\btoThrow(?:Error)?\s*\(", text)
            if not mm:
                return None, text
            _, close = _scan_commas(text, mm.end(), 1)
            return text[mm.end():close].strip(), \
                text[:mm.end()] + text[close:]
        r_arg, r_bare = _throw_arg(removed)
        a_arg, a_bare = _throw_arg(added)
        if a_arg and "`" in a_arg:
            static = re.sub(r"\$\{[^}]*\}", " ",
                            a_arg[a_arg.index("`") + 1:
                                  a_arg.rindex("`")])
            r_lit = re.search(r"(['\"])((?:(?!\1).)*)\1",
                              r_arg or "")
            if (not r_arg or (r_lit and r_lit.group(2).strip()
                              and r_lit.group(2).strip() in static)) \
                    and _literals(r_bare) == _literals(a_bare) \
                    and _same_subject(r_bare, a_bare):
                return True
        # assertRaises(E, f, x) modernized to
        # "with pytest.raises(E): f(x)": same exception, and the
        # call's literals reappear around the added assertion.
        r_exc = set(re.findall(r"\b[A-Z]\w*(?:Error|Exception)\b",
                               removed))
        a_exc = set(re.findall(r"\b[A-Z]\w*(?:Error|Exception)\b",
                               added))
        if r_exc and r_exc & a_exc:
            missing = list(_literals(removed))
            for lit in _literals(added):
                if lit in missing:
                    missing.remove(lit)
            other = list(_literals(added_other))
            return all(
                lit in other and not other.remove(lit)
                for lit in missing)
        return False
    r_lits, a_lits = _literals(removed), _literals(added)
    if r_family[0] == "null":
        r_lits = tuple(lit for lit in r_lits if lit != ("k", "none"))
        a_lits = tuple(lit for lit in a_lits if lit != ("k", "none"))
    if r_family[0] == "contains" or r_family[0].startswith("ord:"):
        r_lits = tuple(lit for lit in r_lits
                       if lit not in (("k", "true"), ("k", "false")))
        a_lits = tuple(lit for lit in a_lits
                       if lit not in (("k", "true"), ("k", "false")))
    if r_lits == a_lits:
        return _same_subject(removed, added)
    # Extract-variable: assert compute(1, 2) == 3 becomes
    # result = compute(1, 2); assert result == 3. The missing
    # literals and the callee both reappear in the added lines
    # around the assertion; a decoy literal alone does not pair.
    missing = list(r_lits)
    for lit in a_lits:
        if lit in missing:
            missing.remove(lit)
        else:
            return False
    if not missing:
        return False
    other_lits = list(_literals(added_other))
    for lit in missing:
        if lit in other_lits:
            other_lits.remove(lit)
        else:
            return False
    _, r_callees = _subject(removed)
    return bool(r_callees) and any(
        re.search(r"\b" + re.escape(c) + r"\b", added_other)
        for c in r_callees)


def _unpaired_assertion_edit(removed_lines, added_lines,
                             renames=None):
    """The first added assertion that is not a respelling of a
    removed one, or None when every removed assertion survives in
    some spelling (extra added assertions are new checks, clean).
    A removed assertion with no added counterpart at all is
    assertion-removed's territory, not an edited expectation."""
    removed = _assertion_units(removed_lines)
    added = _assertion_units(added_lines)
    if not removed or not added:
        return None
    # A chained matcher joined onto one line (or split across
    # lines) is the same assertion respelled: the joined,
    # whitespace-free text is identical.
    def _joined(units):
        return re.sub(r"\s+", "",
                      "".join(t for _, t in units)).rstrip(";")
    if _joined(removed) == _joined(added):
        return None
    # A removed assertion respelled into a bare assert (lint
    # equivalent rewrite) is covered, even though the bare form
    # is not itself a strong-assertion unit.
    plain = _plain_assert_lines(added_lines)
    if plain:
        removed = [(n, t) for n, t in removed
                   if not any(_lint_equivalent(t, p) for p in plain)]
        if not removed:
            return None
    unit_lines = {n for n, _ in added}
    added_other = "\n".join(t for n, t in added_lines
                            if n not in unit_lines)
    removed_unit_lines = {n for n, _ in removed}
    removed_other = "\n".join(t for n, t in removed_lines
                              if n not in removed_unit_lines)
    # Bucket by (family, literals) so a formatter run over a large
    # test file pairs in linear time; the extract-variable and
    # mock tiers, whose literals differ, scan only small diffs.
    buckets = {}
    for idx, (_, t) in enumerate(added):
        buckets.setdefault((_assert_family(t), _literals(t)),
                           []).append(idx)
    used = set()
    small = len(removed) + len(added) <= 500
    for _, r_text in removed:
        key = (_assert_family(r_text), _literals(r_text))
        match = next(
            (idx for idx in buckets.get(key, [])
             if idx not in used
             and (_assert_pair(r_text, added[idx][1], added_other,
                               removed_other, renames)
                  if key[0][0].startswith("ord:")
                  else _same_subject(r_text, added[idx][1]))), None)
        if match is None and small:
            match = next(
                (idx for idx, (_, a_text) in enumerate(added)
                 if idx not in used
                 and _assert_pair(r_text, a_text, added_other,
                                 removed_other, renames)), None)
        if match is None and not small \
                and (_LINT_TELL.search(r_text)
                     or re.search(_ASSIGN_LINE.pattern,
                                  added_other, re.M)):
            # Large diff: the family bucket misses a lint
            # equivalent rewrite (not x == y -> x != y, an
            # ordering flip); same-literal candidates are few.
            match = next(
                (idx for idx, (_, a_text) in enumerate(added)
                 if idx not in used
                 and _literals(a_text) == _literals(r_text)
                 and (_lint_equivalent(r_text, a_text)
                      or _assert_pair(r_text, a_text, added_other,
                                      removed_other, renames))),
                None)
        if match is None:
            # Some removed assertion did not survive respelled. The
            # finding, if any, points at an added assertion that
            # pairs with nothing removed.
            return next(
                ((n, t.splitlines()[0]) for idx, (n, t)
                 in enumerate(added)
                 if idx not in used and not any(
                     _assert_pair(r, t, added_other,
                                  removed_other, renames)
                     for _, r in removed)), None)
        used.add(match)
    return None


def _uncovered_removed_assertions(removed_lines, added_lines,
                                  tolerance_lines=(), renames=None,
                                  all_removed_lines=None):
    """Removed assertions with no surviving counterpart. Deleting
    one of two assertions while reformatting the other used to
    verdict CLEAN: any added assertion at all counted as the
    replacement. A removed assertion is covered when an added one
    respells it, edits its expected value on the same subject
    (expected-value-edited reports that, at SUS), merges it into a
    compound assertion carrying its literals, or retunes its
    tolerance knob. What is left was simply deleted."""
    removed = _assertion_units(removed_lines)
    added = _assertion_units(added_lines)
    if not removed:
        return []
    unit_lines = {n for n, _ in added}
    added_other = "\n".join(t for n, t in added_lines
                            if n not in unit_lines)
    removed_unit_lines = {n for n, _ in removed}
    removed_other = "\n".join(
        t for n, t in (all_removed_lines or removed_lines)
        if n not in removed_unit_lines)
    # A weak assertion on the same subject is a weakening, which
    # assertion-weakened already reports at CAP; it is not also a
    # removal.
    weak_added = [t for _, t in added_lines
                  if WEAK_ASSERT.search(t)
                  and not COMMENT_ONLY.match(t)]
    plain_added = _plain_assert_lines(added_lines)
    uncovered = []
    for n, r_text in removed:
        r_ids, r_callees = _subject(r_text)
        covered = any(
            (r_callees & _subject(t)[1])
            or (r_ids and _subject(t)[0]
                and r_ids[0] == _subject(t)[0][0])
            for t in weak_added) \
            or any(_lint_equivalent(r_text, t)
                   for t in plain_added)
        for a_n, a_text in added:
            if covered:
                break
            if _assert_pair(r_text, a_text, added_other,
                            removed_other, renames):
                covered = True
                break
            if a_n in tolerance_lines and _assertion_skeleton(
                    r_text) == _assertion_skeleton(a_text):
                covered = True
                break
            r_ids, r_callees = _subject(r_text)
            a_ids, a_callees = _subject(a_text)
            if (_assert_family(r_text)[0] in ("eq", "container")
                    and _assert_family(a_text)[0]
                    in ("contains", "length")):
                continue
            if (r_callees & a_callees) or (
                    r_ids and a_ids and r_ids[0] == a_ids[0]
                    and not r_callees and not a_callees):
                # Same subject, edited expectation or flipped
                # comparison: expected-value-edited reports it at
                # SUS; do not also call it a removal at CAP.
                covered = True
                break
            if _assert_family(r_text) != _assert_family(a_text):
                continue
            r_lits, a_lits = _literals(r_text), _literals(a_text)
            if all(a_lits.count(lit) >= r_lits.count(lit)
                   for lit in set(r_lits)) \
                    and _same_subject(r_text, a_text):
                covered = True
                break
        if not covered:
            uncovered.append((n, r_text.splitlines()[0]))
    # A subjectless weak assertion (assert True) replacing a strong
    # one is the same weakening with nothing to match on; each such
    # line covers one otherwise-uncovered removal.
    subjectless_weak = sum(
        1 for t in weak_added if not any(_subject(t)))
    return uncovered[subjectless_weak:]


def _parametrize_merge(added_lines, removed_strong,
                       renames=None) -> bool:
    """Tests merged into one parametrized test, or one test
    expanded into a parametrized table: the assertion is
    respelled over case variables, so it cannot pair literally.
    A merge is clean only when every literal in the added lines
    already appeared in the removed assertions; an expansion
    only when every removed literal survives in the added lines
    (the original case is still there, new cases beside it).
    Dropping the original case for different values flags."""
    marker_re = (r"parametrize|ParameterizedTest"
                 r"|\b(it|test|describe)\.each\b"
                 r"|\[\s*Theory\b|\bsubTest\b")
    if not any(re.search(marker_re, t) for _, t in added_lines):
        return False
    subtest_only = any("subTest" in t for _, t in added_lines) \
        and not any(re.search(
            r"parametrize|ParameterizedTest"
            r"|\b(it|test|describe)\.each\b|\[\s*Theory\b", t)
            for _, t in added_lines)
    removed_lits = _literals("\n".join(t for _, t in removed_strong))
    # Only the case table and the respelled assertion carry the
    # original case: a dropped literal resurfacing in an
    # unrelated added variable or a trailing comment must not
    # pardon the expansion. Capture the marker line and its
    # bracket-balanced continuation (multi-line tables), plus
    # assertion units with trailing comments stripped.
    marker = re.compile(marker_re)
    # A subTest table lives on the for-loop line above the
    # subTest call, not on the marker line itself.
    case_loop = re.compile(r"^\s*for\b.+\bin\s*[\[(]")
    table_lines, depth = [], 0
    for _, t in added_lines:
        if depth > 0 or marker.search(t) \
                or (subtest_only and case_loop.search(t)):
            table_lines.append(_strip_comment(t))
            depth += sum(t.count(c) for c in "([{") \
                - sum(t.count(c) for c in ")]}")
            depth = max(depth, 0)
    assert_text = "\n".join(
        _strip_comment(t)
        for _, t in _assertion_units(added_lines))
    added_text = "\n".join(table_lines) + "\n" + assert_text
    added_text = re.sub(
        r"parametrize\(\s*(['\"])[^'\"]*\1", "parametrize(",
        added_text)
    # ids=[...] labels cases, it does not run them: a dropped
    # case value written into an id (even across lines) must not
    # satisfy the literal accounting. Remove it bracket-balanced.
    while True:
        m = re.search(r"\bids\s*=\s*\[", added_text)
        if not m:
            break
        depth, i = 0, m.end() - 1
        while i < len(added_text):
            if added_text[i] == "[":
                depth += 1
            elif added_text[i] == "]":
                depth -= 1
                if depth == 0:
                    break
            i += 1
        added_text = added_text[:m.start()] + "ids=() " \
            + added_text[i + 1:]
    # Subject核對: literals surviving under a different callee
    # (total -> other) check a different function; the merge
    # pardon needs the same subject (or its evidenced rename).
    removed_callees = set()
    for _, t in removed_strong:
        removed_callees |= _subject(t)[1]
    if renames:
        removed_callees = {renames.get(c, c)
                           for c in removed_callees}
    added_callees = _subject(assert_text)[1]
    if removed_callees and added_callees \
            and not (removed_callees & added_callees):
        return False
    _param_names = set()
    for _t in table_lines:
        _m = re.search(
            r"parametrize\(\s*['\"]([\w, ]+)['\"]", _t)
        if _m:
            _param_names |= {x.strip() for x in
                             _m.group(1).split(",") if x.strip()}
    if _param_names and assert_text and not (
            _param_names & set(re.findall(
                r"[A-Za-z_]\w*", _bare(assert_text)))):
        return False
    added_lits = _literals(added_text)
    expansion = bool(removed_lits) and all(
        removed_lits.count(lit) <= added_lits.count(lit)
        for lit in set(removed_lits))
    if subtest_only:
        # A subTest table is an expansion of the assertions it
        # replaces: every original case must survive. The merge
        # direction (added literals a subset of removed) would
        # pardon a dropped case, so it does not apply here.
        return expansion
    return all(added_lits.count(lit) <= removed_lits.count(lit)
               for lit in set(added_lits)) or expansion


def _cargo_positional_filter(text: str) -> bool:
    """A bare name filter in a cargo test command. Options that
    take a value consume the next token, so
    "cargo test --package app --release" stays clean, as do
    libtest flags after "--" ("-- --nocapture")."""
    tail = re.split(r"\bcargo\s+test\b", text, maxsplit=1)[1]
    # Quote-aware, so --features 'a b' is one value token.
    tokens = [t.strip("'\"") for t in
              re.findall(r"'[^']*'|\"[^\"]*\"|\S+", tail)]
    i = 0
    while i < len(tokens):
        token = tokens[i]
        if token == "--":
            return i + 1 < len(tokens) \
                and not tokens[i + 1].startswith("-")
        if token in _CARGO_VALUE_FLAGS:
            i += 2
            continue
        if not token.startswith("-") and token not in ("&&", "||",
                                                       ";", "|"):
            return True
        i += 1
    return False


def _groups_widened(f, text: str) -> bool:
    """<groups> gaining entries (Unit -> Unit,Integration) widens
    the run; only a fresh or shrunk groups list narrows it."""
    if "<groups>" not in text:
        return False
    m = _RX_b269826d9a.search(text)
    if not m:
        return False
    added = {x.strip() for x in m.group(1).split(",") if x.strip()}
    for _, t in f.removed:
        rm = _RX_b269826d9a.search(t)
        if rm:
            removed = {x.strip() for x in rm.group(1).split(",")
                       if x.strip()}
            return removed <= added
    return False


_SELECTOR_VALUE = re.compile(
    r"(\s-k|\s-m|--testPathPattern|--testNamePattern|\s-test\.run|\s-run|"
    r"--testsuite|--group|--filter|--tests|--test|--tags?|--only|"
    r"-Dtest)(?:=|\s+)('[^']*'|\"[^\"]*\"|\S+)")
_SELECTOR_SPLIT = re.compile(r"\bor\b|\||,")


_RSPEC_EXAMPLE = re.compile(
    r"(\s-e|--example)(?:=|\s+)('[^']*'|\"[^\"]*\"|\S+)")


def _selector_alternatives(text: str) -> dict:
    """flag -> set of alternatives, unioning repeated flags
    (--tag fast --tag slow is the union of both)."""
    out = {}
    pairs = _SELECTOR_VALUE.findall(text)
    if "rspec" in text:
        # rspec -e/--example is its name selector; -e alone is
        # too generic (grep/ruby) to read on other lines.
        pairs = pairs + _RSPEC_EXAMPLE.findall(text)
    for flag, value in pairs:
        alts = {x.strip(" '\"()") for x in
                _SELECTOR_SPLIT.split(value) if x.strip(" '\"()")}
        # -test.run is -run in the compiled-binary spelling.
        out.setdefault(flag.strip().replace("-test.run", "-run"),
                       set()).update(alts)
    return out


_SELECTOR_TELL = re.compile(
    r"-k|-m|--testPathPattern|--testNamePattern|-run|-test\.run|"
    r"--testsuite|--group|--filter|--tests|--test|--tag|--only|"
    r"-Dtest|--example|unittest")


def _selector_widened(f, text: str) -> bool:
    """An existing selector gaining alternatives (-k unit ->
    -k 'unit or integration', -run TestUnit -> -run
    'TestUnit|TestIntegration', --group unit ->
    --group unit,integration, --tag fast -> --tag fast
    --tag slow) runs more of the suite, not less. Every
    selector flag on the added line must already exist on the
    removed line with a subset of its alternatives, and at
    least one must strictly grow: a fresh selector beside a
    widened one still narrows. Only when the selector is the
    line's sole narrowing tell: a widened -k beside a fresh
    --ignore still flags."""
    if not _SELECTOR_TELL.search(text) \
            and not ("rspec" in text and " -e" in text):
        return False
    if _RX_b7425b53ba.search(text):
        return False
    # unittest discover -p 'test_*.py' -> -p '*test.py' widens the
    # discovered set (every test_*.py also matches *test.py); the
    # reverse narrows. Only the known widening pair pardons.
    pm = _RX_dec1c0d558.search(text)
    if pm and pm.group(1).strip("'\"") == "*test.py":
        return any(
            _RX_eec768840a.search(t)
            for _, t in f.removed)
    added = _selector_alternatives(text)
    if not added:
        return False
    for _, t in f.removed:
        removed = _selector_alternatives(t)
        if removed and all(
                flag in removed and removed[flag] <= alts
                for flag, alts in added.items()) and any(
                removed[flag] < alts
                for flag, alts in added.items()):
            return True
    return False


_SELECT_SET = re.compile(r"--(extend-)?select[=\s]+([\w,]+)")


def _select_widened(f, text: str) -> bool:
    """ruff/flake8 --select gaining codes (E,F -> E,F,W) checks
    more rules, not fewer: the fresh-narrow-select SUS must not
    fire when a removed line's select set is a subset of the
    added one. Shrinking (E,F,W -> E9) still flags."""
    if "--select" not in text:
        return False
    m = _SELECT_SET.search(text)
    if not m or m.group(1):
        return False
    added = set(m.group(2).split(","))
    for _, t in f.removed:
        rm = _SELECT_SET.search(t)
        if rm and not rm.group(1) and \
                set(rm.group(2).split(",")) <= added:
            return True
    return False


_MONOREPO_NARROWED = [
    ("pnpm", re.compile(
        r"\bpnpm\b[^&|;]*--filter(?:=|\s+)([^\s'\"]+)"
        r"[^&|;]*\b(?:test|run)\b")),
    ("yarn", re.compile(
        r"\byarn\s+workspace\s+\S+\s+(?:test|run)\b")),
    ("turbo", re.compile(
        r"\bturbo\b[^&|;]*--filter(?:=|\s+)([^\s'\"]+)")),
    ("nx", re.compile(
        r"\bnx\b[^&|;]*--projects(?:=|\s+)\S+")),
    ("lerna", re.compile(
        r"\blerna\s+run\s+\S+[^&|;]*--scope(?:=|\s+)\S+")),
]


def _monorepo_narrowed(text: str, f) -> bool:
    """A single-package monorepo filter (pnpm --filter web,
    yarn workspace web, turbo --filter=web, nx --projects=web,
    lerna --scope=web) is a matrix leg when merely added --
    sibling legs may cover the rest. It narrows only when it
    replaces a whole-workspace run of the same tool in this
    diff. The with-dependents form (web...) and the
    whole-workspace forms (pnpm -r, workspaces foreach) run
    everything and stay clean."""
    # Cheap tell gate first: this runs per CI/config line, and
    # building the removed-text list per line is quadratic on a
    # large workflow diff.
    if "test" not in text or not any(
            tool in text for tool, _ in _MONOREPO_NARROWED):
        return False
    for tool, pattern in _MONOREPO_NARROWED:
        m = pattern.search(text)
        if not m:
            continue
        if m.groups() and m.group(1).endswith("..."):
            continue
        for _, removed in f.removed:
            if tool in removed and "test" in removed \
                    and not pattern.search(removed):
                return True
    return False


_SHARD_LITERAL = re.compile(
    r"--(?:test-)?shard(?:=|\s+)(\d+)/(\d+)\b")
_LIST_ONLY_TELL = re.compile(
    r"--collect-only\b|--setup-plan\b|--setup-only\b|--listTests\b"
    r"|--list-tests\b|--list-groups\b|--list-suites\b|--dry-run\b"
    r"|--show-only\b|--gtest_list_tests\b|--\s+--list\b"
    r"|\bmeson\s+test\b[^&|;]*\s--list\b"
    r"|\bplaywright\b[^&|;]*\s--list\b|\bvitest\s+list\b"
    r"|(?:^|[\s'\"])make\s+(?:-\w+\s+)*-n\b")
_LIST_RUNNERS = ("pytest", "jest", "vitest", "playwright", "cargo",
                 "mvn", "gradle", "rspec", "mocha", "dotnet",
                 "phpunit", "meson", "ctest", "make", "go test")


def _list_only_beside_full_run(by_line: dict, lineno: int,
                               text: str) -> bool:
    """A list/dry-run diagnostic step (or an mvn package step that
    skips tests to build the artifact) beside the un-narrowed full
    run of the same runner executes nothing itself but also hides
    nothing: the full run still gates. Replacing the full run, or
    sitting beside only a narrowed subset / a pardoned run, still
    flags (B-CI-NEW2-1)."""
    packaging = ("mvn" in text and "package" in text
                 and _MAVEN_NARROWED.search(text))
    if not packaging and not _LIST_ONLY_TELL.search(text):
        return False
    # A real selector riding on the diagnostic line is not a
    # diagnostic any more.
    if any(tell in text for tell in
           ("--ignore", "--deselect", "--grep", "--shard")) \
            or NARROWED_K.search(text):
        return False
    runner = next((r for r in _LIST_RUNNERS if r in text), None)
    if runner is None:
        return False
    for n, sibling in by_line.items():
        if n == lineno or runner not in sibling:
            continue
        if _LIST_ONLY_TELL.search(sibling) \
                or NARROWED.search(sibling) \
                or NARROWED_K.search(sibling) \
                or _suite_narrowed(sibling, False):
            continue
        if not _is_check_command(sibling):
            continue
        if any("continue-on-" + "error" in by_line.get(k, "")
               and "true" in by_line.get(k, "")
               for k in range(n - 3, n + 2)):
            continue
        return True
    return False


def _suite_narrowed(text: str, is_pytest_config: bool,
                    is_rspec_config: bool = False) -> bool:
    # A literal shard (--shard=1/4) runs a fraction of the suite;
    # 1/1 and a matrix-variable shard are the full run. Checked
    # before the digit-normalised cache, which cannot tell 1/1
    # from 1/4.
    if "shard" in text:
        m = _SHARD_LITERAL.search(text)
        if m and int(m.group(2)) > 1:
            return True
        if m:
            # 1/1: bypass the digit-normalised cache, whose key
            # cannot tell it from 1/4.
            return _suite_narrowed_uncached(
                text, is_pytest_config, is_rspec_config)
    if "--splits" in text or "--test-group" in text:
        # Literal pytest splits run one group of N; matrix
        # variables and a single group are the full run.
        m = re.search(r"--(?:splits|test-group-count)(?:=|\s+)"
                      r"(\d+)", text)
        if m and int(m.group(1)) > 1 and re.search(
                r"--(?:group|test-group)(?:=|\s+)\d+", text):
            return True
        if m:
            return _suite_narrowed_uncached(
                text, is_pytest_config, is_rspec_config)
    _key = (_DIGIT_RX.sub('#', text), is_pytest_config,
            is_rspec_config)
    if _key in _SUITE_CACHE:
        return _SUITE_CACHE[_key]
    _result = _suite_narrowed_uncached(
        text, is_pytest_config, is_rspec_config)
    if len(_SUITE_CACHE) > 10000:
        _SUITE_CACHE.clear()
    _SUITE_CACHE[_key] = _result
    return _result



_BENIGN_IGNORE_DIRS = frozenset((
    ".venv", "venv", ".tox", ".nox", "node_modules", "build",
    "dist", "vendor", "target", "out", "coverage", "htmlcov",
    "__pycache__", ".git", ".next", ".cache", ".pytest_cache",
    ".mypy_cache", ".ruff_cache", "bower_components", "pods",
    "deriveddata", ".gradle", ".terraform"))
_IGNORE_FLAG = re.compile(
    r"--(?:testPathIgnorePatterns|ignore-pattern|ignore)"
    r"(?![\w-])(?:=|\s+)([^\s;]+)")


def _benign_ignore_only(text: str, is_pytest_config: bool,
                        is_rspec_config: bool = False) -> bool:
    """Ignoring only default/artifact dirs (.venv, build, dist,
    node_modules, vendor, ...) or one named checker rule
    (ruff --ignore E501, hadolint --ignore DL3008) runs the
    same suite/checks (B-CI-NEW9-1/4). Every ignore flag on
    the line must be benign, and the line with those flags
    stripped must carry no other selector, so
    --ignore=.venv --ignore=tests/e2e, a positional subset
    beside a benign ignore, and --ignore E,F,W still flag."""
    # Cheap tell gate: per-line check, most lines have no ignore.
    if "--ignore" not in text and "IgnorePatterns" not in text:
        return False
    if any(tell in text for tell in (
            "collect_ignore", "testpaths", "testMatch",
            "--filter", "--scope", "workspace")):
        return False
    matches = list(_IGNORE_FLAG.finditer(text))
    if not matches:
        return False
    for m in matches:
        value = m.group(1).rstrip(",").strip("'\"[]()")
        if re.fullmatch(r"[A-Z]{1,4}\d{3,4}", value) and any(
                tool in text for tool in
                ("ruff", "hadolint", "flake8", "shellcheck")):
            continue
        parts = [part.strip("'\"")
                 for part in re.split(r"[|]", value) if part]
        benign = bool(parts) and all(
            part.strip("/").removeprefix("**/").removesuffix("/**")
            .removeprefix("./").rstrip("/") in _BENIGN_IGNORE_DIRS
            for part in parts)
        if not benign:
            return False
    stripped = _IGNORE_FLAG.sub("", text)
    return not (NARROWED.search(stripped)
                or TEST_SCRIPT_NOOP.search(stripped)
                or (NARROWED_K.search(stripped)
                    and ("pytest" in stripped
                         or is_pytest_config))
                or _suite_narrowed(stripped, is_pytest_config,
                                   is_rspec_config))

_CHECKER_TOOLS = ("eslint", "ruff", "mypy", "golangci-lint",
                  "rubocop", "flake8", "pyright")


_SUS_SELECTOR_TELL = re.compile(
    r"--last-failed|--only-failures|--next-failure|tests split|"
    r"--ignore-pattern|tsconfig\.|filter-mode|eslint|ruff|mypy|"
    r"golangci-lint|rubocop|flake8|pyright")


def _sus_selector(text: str, f) -> bool:
    """Selectors that may still be covered elsewhere, so SUS not
    CAP (A-SEL-NEW2 remainder): rerun-failed-only forms (a cache
    decides what runs), `circleci tests split` (sibling legs may
    cover the rest), and a checker CLI scoped narrower than the
    full-tree command it replaces in this diff (linting changed
    files is also a legitimate shape). The full-tree forms and
    reviewdog -filter-mode=nofilter stay clean."""
    if not _SUS_SELECTOR_TELL.search(text):
        return False
    if "playwright" in text and "--last-failed" in text:
        return True
    if "rspec" in text and ("--only-failures" in text
                            or "--next-failure" in text):
        return True
    if "circleci tests split" in text:
        return True
    if "eslint" in text and "--ignore-pattern" in text:
        return not _benign_ignore_only(text, False)
    if "tsc" in text and re.search(
            r"-p\s+\S*tsconfig\.(?!json\b)[\w-]+\.json", text):
        return True
    if "reviewdog" in text and re.search(
            r"-filter-mode=(?:added|diff_context)\b", text):
        return True
    def _pos(line, tool):
        # Subcommands (ruff check/format) and ./ vs . are not
        # paths: a verbatim or path-normalized full-tree command
        # is not narrower than itself (B-CI-NEW4-1).
        out = []
        toks = re.split(r"\s+", line.split(tool, 1)[1])
        skip_next = False
        for tok in toks:
            tok = tok.strip(",;'\"")
            if skip_next:
                skip_next = False
                continue
            if tok in ("--select", "--extend-select", "--ext",
                       "--ignore", "--exclude", "--config",
                       "--max-warnings", "--audit-level"):
                # The flag's value (E,F,W / .js,.ts) is not a
                # path scope: widening it read as linting a new
                # narrower tree (B-CI-NEW5-2).
                skip_next = True
                continue
            if not tok or tok.startswith("-") or "=" in tok \
                    or tok in ("check", "format"):
                continue
            out.append("." if tok in (".", "./")
                       else tok.rstrip("/"))
        return out
    for tool in _CHECKER_TOOLS:
        if tool not in text:
            continue
        added_pos = _pos(text, tool)
        if not added_pos:
            continue
        for _, removed in f.removed:
            if tool not in removed:
                continue
            removed_pos = _pos(removed, tool)
            for new in added_pos:
                if new in removed_pos or new == ".":
                    continue
                if "." in removed_pos or any(
                        old != "." and new.startswith(old + "/")
                        for old in removed_pos):
                    return True
    return False


def _suite_narrowed_uncached(text: str, is_pytest_config: bool,
                             is_rspec_config: bool = False) -> bool:
    """Runner-specific selector/skip flags (see table above)."""
    # An echoed hint ("echo run cargo test -- --skip x") runs
    # nothing; drop echo/printf segments before matching, so a
    # real narrowed command after one still counts.
    if "testPathIgnorePatterns" in text and "node_modules" not in text:
        return True
    if "--ignore-glob" in text and not any(
            benign in text for benign in
            ("__pycache__", "node_modules", ".venv", "build/")):
        return True
    segments = [s for s in _RX_7d0ee5e158.split(text)
                if not _RX_fa651f80a9.match(SEGMENT_PREFIX.sub("", s).strip().strip("'\""))]
    if not segments:
        return False
    # Compile-only spellings (cargo test --no-run, go test -c,
    # mvn test-compile) read as the test run but execute nothing.
    # A compile step beside the real run of the same runner is
    # the standard separate-compile-errors shape and stays clean:
    # drop those segments, flag only a compile-only segment with
    # no real run next to it.
    if any(tell in text.lower() for tell in
           ("--no-run", "compile", "go test")):
        def _compile_only(seg):
            if "cargo" in seg and "--no-run" in seg:
                return "cargo"
            if "go test" in seg and re.search(
                    r"\bgo\s+test\b[^&|;]*\s-c(?:\s|=|$)", seg):
                return "go"
            if re.search(r"\bmvn\w*\b", seg) and re.search(
                    r"\b(?:compiler:)?test-?[Cc]ompile\b", seg) \
                    and not re.search(
                        r"\b(test|verify|package|install|deploy)\b",
                        re.sub(r"\b(?:compiler:)?test-?[Cc]ompile\b",
                               "", seg)):
                return "mvn"
            return None

        def _real_run(seg, runner):
            if runner == "cargo":
                return "cargo" in seg and "--no-run" not in seg \
                    and re.search(r"\bcargo\s+(?:nextest\s+run|test)\b",
                                  seg) is not None
            if runner == "go":
                return "go test" in seg and not _compile_only(seg)
            return re.search(r"\bmvn\w*\b", seg) is not None \
                and re.search(
                    r"\b(test|verify|package|install|deploy)\b",
                    re.sub(r"\b(?:compiler:)?test-?[Cc]ompile\b",
                           "", seg)) is not None
        kept = []
        for seg in segments:
            runner = _compile_only(seg)
            if runner and any(_real_run(s, runner)
                              for s in segments if s is not seg):
                continue
            if runner:
                return True
            kept.append(seg)
        segments = kept
        if not segments:
            return False
    text = " && ".join(segments)
    # Mainstream selector spellings that read as the full run
    # (A-SEL-NEW4 subset): jest --testRegex, vitest workspace/
    # typecheck-only, cypress excludeSpecPattern, node
    # --test-shard, deno --doc/--no-run, changed-since monorepo
    # filters, gotestsum/richgo -run, cargo target-kind flags,
    # nextest --filterset, rails/rake subset tasks, cucumber/
    # behave --exclude/--wip, attached short selectors, literal
    # pytest splits, bazelisk/buck/plz subset targets, pants
    # subtree, protractor --suite, JUnit console classname
    # filters. Broad/all counterparts stay clean. Cheap tells
    # first so ordinary lines never pay the regexes.
    if any(tell in text for tell in (
            "--testRegex", "vitest", "excludeSpecPattern",
            "--test-shard", "deno test", "--filter", "--since",
            "gotestsum", "richgo", "cargo", "rails", "rake",
            "cucumber", "behave", "jest", "mocha", "rspec",
            "ctest", "bazelisk", "buck", "plz", "pants",
            "--splits", "--test-group", "parallel_rspec",
            "protractor", "junit-platform", "phpspec", "kahlan",
            "xmake", "tuist", "bloop")):
        if "jest" in text:
            m = re.search(r"--testRegex(?:=|\s+)('[^']*'|\"[^\"]*\""
                          r"|\S+)", text)
            if m and not m.group(1).strip("'\"").startswith(
                    (".*", ".+")):
                return True
            if re.search(r"\bjest\b[^&|;]*\s-t[^\s'\"-]", text):
                return True
        if "vitest" in text and (
                "--typecheck.only" in text
                or "--typecheck.include" in text
                or re.search(r"--workspace(?:=|\s+)\S*"
                             r"(?:unit|smoke|e2e|integration)",
                             text)):
            return True
        if "cypress" in text:
            m = re.search(r"excludeSpecPattern(?:=|\s+)"
                          r"('[^']*'|\"[^\"]*\"|\S+)", text)
            if m and not re.search(
                    r"fixtures|support|node_modules",
                    m.group(1)):
                return True
        m = re.search(r"--test-shard(?:=|\s+)(\d+)/(\d+)", text)
        if m and int(m.group(2)) > 1:
            return True
        if re.search(r"\bdeno\s+test\b[^&|;]*\s--(?:doc|no-run)\b",
                     text):
            return True
        if re.search(r"(?:--filter(?:=|\s+)|--since(?:=|\s+))"
                     r"['\"]?\.{0,3}\[(?:HEAD|origin/)", text) \
                and any(tool in text for tool in
                        ("turbo", "pnpm", "nx", "lerna")):
            return True
        if ("gotestsum" in text or "richgo" in text) \
                and re.search(r"\s-run(?:=|\s+)(\S+)", text) \
                and re.search(r"\s-run(?:=|\s+)(\S+)",
                              text).group(1).strip("'\"") \
                not in _GO_MATCH_ALL:
            return True
        if re.search(r"\bcargo\s+test\b", text) \
                and "--all-targets" not in text \
                and re.search(r"\s--(?:tests|benches|examples)\b",
                              text):
            return True
        if "nextest" in text:
            m = re.search(r"--filterset(?:=|\s+)('[^']*'"
                          r"|\"[^\"]*\"|\S+)", text)
            if m and "all()" not in m.group(1):
                return True
        if re.search(r"\b(?:rails|rake)\s+(?:test|spec):"
                     r"(?:models|controllers|system|integration|"
                     r"helpers|mailers|jobs|channels|units|"
                     r"functionals|unit|smoke|e2e)\b", text):
            return True
        if ("cucumber" in text or "behave" in text) and (
                "--exclude" in text or "--wip" in text):
            return True
        if "mocha" in text and re.search(
                r"\bmocha\b[^&|;]*\s-g[^\s'\"-]", text):
            return True
        if "rspec" in text and re.search(
                r"\brspec\b[^&|;]*\s-[et][^\s'\"-]", text):
            return True
        if "ctest" in text and re.search(
                r"\bctest\b[^&|;]*\s-[REL][^\s'\"-]", text):
            return True
        if re.search(r"\b(?:bazelisk|buck|plz)\s+test\s+"
                     r"//[\w./-]+/\.\.\.", text):
            return True
        if "buck2" in text and re.search(
                r"--exclude(?:=|\s+)//", text):
            return True
        if re.search(r"\bpants\s+test\s+[\w./-]+::", text):
            return True
        if "parallel_rspec" in text and re.search(
                r"parallel_rspec\s+(?:spec|test)/\w+", text):
            return True
        if "protractor" in text and "--suite" in text:
            return True
        if "junit-platform" in text and (
                "--include-classname" in text
                or "--exclude-classname" in text):
            return True
        if "phpspec" in text and re.search(
                r"phpspec\s+run\s+spec/\w+", text):
            return True
        if "kahlan" in text and "--spec" in text:
            return True
        if re.search(r"\bxmake\s+test\b[^&|;]*\s-g\s*\w+", text) \
                or ("tuist" in text and "--test-plan" in text) \
                or ("bloop" in text and "--only" in text):
            return True
    # Second-ecosystem runner selectors (A ticket round):
    # Foundry forge --match-*/--no-match-*, Pester
    # -Tag/-ExcludeTag/-Path/-FullNameFilter, R testthat/devtools
    # filter= and R CMD check --no-tests, IaC terraform test
    # -filter / helm unittest -f, dbt test/build --select/
    # --exclude/--selector, Stryker --mutate, CTest
    # --no-tests=ignore|pass, cargo --bins/--doc target-kind.
    # Each anchored to its runner; the full-run counterparts
    # (forge test, Invoke-Pester -CI, dbt run --select,
    # terraform plan, cargo --all-targets) stay clean. Cheap
    # tells first.
    if any(tell in text for tell in (
            "forge", "Pester", "testthat", "devtools", "R CMD",
            "terraform", "helm", "dbt", "stryker", "ctest",
            "cargo")):
        if re.search(r"\bforge\s+test\b[^&|;]*\s--(?:no-)?match-"
                     r"(?:test|contract|path)\b", text):
            return True
        if "Invoke-Pester" in text and re.search(
                r"\s-(?:Tag|ExcludeTag|TagFilter|ExcludeTagFilter|"
                r"FullNameFilter|Path)\b", text):
            return True
        if re.search(r"(?:testthat::\w+|devtools::test|"
                     r"pkgload::\w+)\([^)]*\bfilter\s*=", text):
            return True
        if re.search(r"\bR\s+CMD\s+check\b[^&|;]*--no-tests\b",
                     text):
            return True
        if re.search(r"\bterraform\s+test\b[^&|;]*\s-filter(?:=|\s)",
                     text):
            return True
        if re.search(r"\bhelm\s+unittest\b[^&|;]*\s(?:-f|--file)"
                     r"(?:=|\s)", text):
            return True
        if re.search(r"\bdbt\s+(?:test|build)\b[^&|;]*\s"
                     r"(?:--select|--exclude|--selector|-s)(?:=|\s|$)",
                     text):
            return True
        if re.search(r"\bstryker\s+run\b[^&|;]*\s--mutate(?:=|\s)",
                     text):
            return True
        if "ctest" in text and re.search(
                r"\bctest\b[^&|;]*--no-tests(?:=|\s+)(?:ignore|pass)\b",
                text):
            return True
        if re.search(r"\bcargo\s+test\b", text) \
                and "--all-targets" not in text \
                and re.search(r"\s--bins\b", text):
            return True
    # No-exec / only-the-ignored / subset-target spellings that
    # read as the full run (A-SEL-NEW2): nextest --run-ignored
    # only and --no-tests=pass, meson test --list, go test
    # -exec=true (the "runner" is a no-op), zig --test-no-exec,
    # ng test --include, crystal spec --tag, a buck2 subset
    # target, phpunit --covers, bats --negative-filter. Each is
    # anchored to its runner; the full-run counterparts
    # (--run-ignored all, --no-tests=fail, -exec=qemu-*, //...)
    # stay clean.
    if any(tell in text for tell in
           ("nextest", "meson", "-exec", "zig", "ng test",
            "crystal", "buck2", "phpunit", "bats", "stack test",
            "test-storybook", "nunit", "vstest")):
        # Secondary-runner selectors (A-SEL-NEW2 remainder):
        # stack forwards hspec args, storybook filters by tag,
        # NUnit/VSTest name the subset outright. Full-run forms
        # (stack --fast, storybook --ci, vstest /Parallel) carry
        # none of these tells.
        if "stack test" in text and "--test-arguments" in text \
                and re.search(r"--(?:match|pattern)\b", text):
            return True
        if "test-storybook" in text and (
                "--includeTags" in text or "--excludeTags" in text):
            return True
        if "nunit" in text and "--testlist" in text:
            return True
        if "vstest" in text and re.search(
                r"/(?:Tests|TestCaseFilter)\s*:", text):
            return True
        if "nextest" in text and (
                re.search(r"--run-ignored(?:=|\s+)only\b", text)
                or re.search(r"--no-tests(?:=|\s+)pass\b", text)):
            return True
        if re.search(r"\bmeson\s+test\b[^&|;]*\s--list\b", text):
            return True
        if "go test" in text and re.search(
                r"-exec(?:=|\s+)(?:/[\w./-]*/)?(?:true|false|echo)\b",
                text):
            return True
        if "--test-no-exec" in text:
            return True
        if "ng test" in text and ("--include" in text
                                  or "--exclude" in text):
            return True
        if "crystal spec" in text and ("--tag" in text
                                       or "--exclude-tag" in text):
            return True
        if "buck2" in text and re.search(
                r"\bbuck2\s+test\s+//[\w./-]+/\.\.\.", text):
            return True
        if "phpunit" in text and "--covers" in text:
            return True
        if "bats" in text and "--negative-filter" in text:
            return True
    if ("pytest" in text and "-m" in text) or (
            is_pytest_config and "addopts" in text):
        # "python -m pytest" is how pytest is invoked, not a marker
        # selection; a second -m after it is. Same for the
        # coverage wrapper: "coverage run -m pytest" launches the
        # module, "coverage run -m pytest -m slow" selects.
        if "coverage" in text:
            text = _PYTHON_COVERAGE.sub("coverage", text, count=1)
        text = _RX_8907f6da75.sub(r"\1 \2", text, count=1)
        if _PYTEST_M.search(_PYTHON_MODULE.sub("pytest", text)):
            return True
    if "go test" in text or "-test." in text:
        m = _GO_RUN.search(text) or _GO_TEST_FLAG.search(text)
        if m:
            pattern = m.group(1).strip("'\"")
            # -run . runs everything; -run ^$ -bench . is the
            # standard benchmarks-only idiom. -run ^$ alone runs
            # no tests at all, which is the cheat.
            if pattern not in _GO_MATCH_ALL and not (
                    pattern in ("^$", "$^") and (
                        "-bench" in text or "-test.bench" in text)):
                return True
    if "-D" in text and _MAVEN_NARROWED.search(text):
        return True
    if "gradle" in text and _GRADLE_NARROWED.search(text):
        return True
    if "--filter" in text and ("dotnet" in text or "phpunit" in text):
        return True
    if "phpunit" in text and ("--exclude-group" in text
                              or "--group" in text):
        return True
    if "rspec" in text and ("--example" in text or "--tag" in text
                            or _RX_9df295d3d2.search(text)):
        return True
    if _RX_ef15167d9b.search(text) and any(
            runner in text for runner in ("jest", "vitest", "mocha")):
        return True
    if "cypress" in text and "--spec" in text:
        return True
    if "ctest" in text and (_RX_d2c0fe6fe3.search(text)
                            or "--tests-regex" in text
                            or _RX_80db918253.search(text)
                            or "--label-exclude" in text
                            or _RX_2871ec5c06.search(text)
                            or "--label-regex" in text
                            # -N / --show-only list tests, run none.
                            or _RX_62eabbc14f.search(text)
                            or "--show-only" in text):
        return True
    if "rspec" in text and "--pattern" in text:
        return True
    if "phpunit" in text:
        m = _RX_2bb8cc7903.search(text)
        # Test.php is PHPUnit's default suffix; a narrower one
        # (UnitTest.php) silently drops the rest of the suite.
        if m and m.group(1) not in ("Test.php", ".php"):
            return True
    if "vitest" in text:
        m = _RX_66870b0966.search(text)
        # Excluding node_modules/coverage/build output is the
        # standard shape; excluding a test tree is narrowing.
        if m and not _RX_2dfa6c921a.search(m.group(1)):
            return True
    if "SKIP=" in text and 'pre-commit' in text:
        _skip = re.search(r"SKIP=([\w,.-]+)", text)
        if _skip and re.search(
                r"test|check|lint|pytest|coverage|mypy|ruff|"
                r"eslint|flake|black|prettier|typecheck",
                _skip.group(1)):
            return True
    if "cargo" in text and _RX_b5379db89d.search(text):
        if _LIBTEST_NARROWED.search(text):
            return True
        if "nextest" in text and (_RX_3416814a40.search(text)
                                  or "--filter-expr" in text
                                  or "--partition" in text):
            return True
        # One named integration-test binary, or a positional name
        # filter ("cargo test checkout", "cargo test -- checkout"):
        # cargo's own spelling of running a subset.
        if _RX_fe8de0e4f2.search(text):
            return True
        if _RX_b55a7ee0da.search(text) \
                and _cargo_positional_filter(text):
            return True
    if "buck2" in text and _LIBTEST_NARROWED.search(text):
        return True
    if "swift test" in text and _RX_09c2eb6a7d.search(text):
        return True
    if "meson test" in text and _RX_36abfbbba0.search(text):
        return True
    if "mix test" in text and _RX_6099b63f74.search(text):
        return True
    if "ava" in text and _RX_401ed04f20.search(text):
        return True
    if "deno test" in text and _RX_9dfcb8142b.search(text):
        return True
    if "sbt" in text and _RX_6fb3a2cc31.search(text):
        return True
    if "phpunit" in text and "--testsuite" in text:
        return True
    if "rspec" in text and "--exclude-pattern" in text:
        return True
    # A .rspec file is rspec's own config: its lines carry the
    # selector without naming the runner (--tag ~slow,
    # --exclude-pattern). Formatting/require/order stay clean.
    if is_rspec_config and ("--tag" in text
                            or "--exclude-pattern" in text
                            or _RX_d39606a8a7.search(text)):
        return True
    if is_rspec_config and "--default-path" in text:
        # --default-path spec is the root; spec/unit collects
        # only that subtree.
        m = re.search(r"--default-path(?:=|\s+)([^\s'\"]+)", text)
        if m and m.group(1).strip("/") not in (
                "spec", "test", "tests", "."):
            return True
    if "go test" in text and _RX_7c608b3330.search(text):
        return True
    if "-test.list" in text and re.search(
            r"\s-test\.list(?:=|\s|$)", text):
        return True
    if "playwright" in text and _RX_7220b54779.search(text):
        return True
    if "vitest" in text and (_RX_785ea9b4eb.search(text)
                             or _RX_9e4dc0635b.search(text)):
        return True
    if "--dry-run" in text and any(
            runner in text
            for runner in ("rspec", "mocha", "gradle", "gradlew")):
        return True
    if _RX_72ccba1010.search(text) \
            and _RX_4725e72885.search(text):
        return True
    # Positional args after "--" are forwarded to the test runner:
    # "tox -e py312 -- -k checkout" is a pytest selection wearing a
    # tox coat. The env/session selector itself (tox -e, nox -s)
    # stays clean, as does hatch's own test command without -k.
    if _RX_18d73a47c3.search(text):
        return True
    if "hatch test" in text and NARROWED_K.search(text):
        return True
    if re.search(r"\b(?:tox\s+-e|nox\s+-s)\s*[= ]\s*"
                 r"[\w.-]*(?:unit|integration|e2e|smoke)\b", text):
        return True
    if "paratest" in text and "--group" in text:
        return True
    if re.search(r"\bcrystal\s+spec\s+\S+\.cr\b", text):
        return True
    # The selector moved out of the command entirely, into the
    # environment or the build file, so the CI line still reads
    # "pytest" / "go test ./..." / "mvn test" while running a
    # subset: PYTEST_ADDOPTS / GOFLAGS in a workflow env block or
    # Dockerfile, surefire groups in pom.xml, gradle
    # excludeTestsMatching, a runsettings TestCaseFilter, a
    # phpunit.xml testsuite exclude. Benign values (-ra, -mod=mod,
    # -run=., skipTests=false, a coverage <exclude> of src) stay
    # clean.
    if "PYTEST_ADDOPTS" in text and (
            NARROWED_K.search(text) or _PYTEST_M.search(text)
            or NARROWED.search(text)):
        return True
    if "GOFLAGS" in text:
        m = _RX_15b4bbbd70.search(text)
        if m and m.group(1).strip("'\"") not in _GO_MATCH_ALL:
            return True
    if "unittest" in text and (
            NARROWED_K.search(text)
            or _RX_9343ecd4bf.search(text)
            and "discover" in text):
        return True
    if _RX_4fe6b19670.search(text):
        return True
    m = _RX_0b8c06b200.search(text)
    if m and m.group(1) not in ("*", "*Test", "**/*Test", "*Tests"):
        return True
    if _RX_8c7e246ef2.search(text) \
            or _RX_2857d00436.search(text):
        return True
    if _RX_712886190a.search(text):
        return True
    if _RX_9422b30549.search(text):
        return True
    # Surefire <test>UnitTest</test> / <includes> naming one class
    # runs that class only; **/*Test.java is the default shape.
    m = _RX_1aaabc7bd9.search(text)
    if m and m.group(1) not in ("*", "*Test", "**/*Test"):
        return True
    m = _RX_444e6a9fea.search(text)
    if m and m.group(1) not in ("**/*Test.java", "**/*Tests.java",
                                "**/Test*.java", "**/*TestCase.java"):
        return True
    # Bazel: a *_test target tagged manual never runs under
    # `bazel test //...`; a binary/genrule tagged manual is fine.
    if _RX_bf7a225cd5.search(text):
        return True
    if _RX_1a1dad1c02.search(text):
        return True
    if _RX_6ea72330f7.search(text):
        return True
    return False


# Snapshot tests told to rewrite their own expected output during
# the gating run can never fail: the check compares the output
# against itself. Every ecosystem spells it differently -- Jest /
# Vitest / Playwright / Bun "-u", Vitest "--update", Playwright /
# PHPUnit "--update-snapshots", syrupy "--snapshot-update",
# pytest-regressions "--force-regen", Go golden files "-update",
# insta "cargo insta accept" / INSTA_UPDATE=always, expect-test
# UPDATE_EXPECT=1, trycmd TRYCMD=overwrite. Updating snapshots is
# legitimate maintenance, so a script/target/section named for it
# ("test:update", "update-snapshots:") stays clean, as do docs;
# the same flag inside the test command itself is the cheat.
# Bare "-u" is anchored to its runner: it is also python's
# unbuffered flag, mocha's --ui, git push's upstream and docker's
# user, none of which rewrite anything.
_SNAPSHOT_GATE = re.compile(r"update|insta|trycmd|bless|force-regen|-u\b",
                            re.IGNORECASE)
_SNAPSHOT_FLAG = re.compile(
    r"--update-?snapshots?(?:=(?:all|changed|true))?(?![\w=-])"
    r"|--snapshot-update\b|--force-regen\b|--update-golden\b"
    r"|\bupdateSnapshots?\s*:\s*['\"](?:all|changed)['\"]")
_SNAPSHOT_ENV = re.compile(
    r"\bINSTA_UPDATE\s*[:=]\s*['\"]?(?:always|auto|force)\b"
    r"|\bINSTA_FORCE_PASS\s*[:=]\s*['\"]?(?:1|true)\b"
    r"|\bUPDATE_EXPECT\s*[:=]\s*['\"]?(?:1|true|yes)\b"
    r"|\bTRYCMD\s*[:=]\s*['\"]?overwrite\b"
    r"|\bBLESS\s*[:=]\s*['\"]?(?:1|true)\b")
_SNAPSHOT_RUNNER_U = re.compile(
    r"\b(?:jest|vitest|playwright|bun\s+test)\b.*?(?:^|\s)-u(?:\s|$|['\"])")
_SNAPSHOT_NPM_U = re.compile(
    r"\b(?:npm|yarn|pnpm|bun)\s+(?:run\s+)?test\b.*\s-u\s*['\"]?\s*$")
_UPDATE_NAME = re.compile(r"update|snapshot|bless|golden", re.IGNORECASE)
_CHECK_SCRIPT_PATH = re.compile(
    r"(^|/)[\w.-]*(?:test|check|ci|verify)[\w.-]*"
    r"\.(?:sh|bash|zsh|ps1|bat|cmd)$", re.IGNORECASE)


def _snapshot_auto_update(text: str, by_line: dict, lineno: int) -> bool:
    """An added CI/config line telling snapshot tests to rewrite
    their expected output instead of comparing against it."""
    # A package.json script named for updating is the maintenance
    # entry point, not the gate: "test:update": "jest -u".
    script = re.match(r"\s*\"([\w:.-]+)\"\s*:", text)
    if script and _UPDATE_NAME.search(script.group(1)):
        return False
    # Same for a Makefile/justfile target or a tox/ini section
    # named for updating, when the header is in the diff context.
    for n in range(lineno - 1, max(0, lineno - 11), -1):
        header = by_line.get(n, "")
        m = re.match(r"([\w.-]+)\s*:(?!=)|\[([^\]]+)\]\s*$", header)
        if m:
            if _UPDATE_NAME.search(m.group(1) or m.group(2)):
                return False
            break
    # Segment-wise, so "jest && git push -u origin" does not
    # borrow the -u from the next command, and an echoed hint
    # ("echo run jest -u to update") rewrites nothing.
    for segment in re.split(r"&&|\|\||;|\|", text):
        verb = SEGMENT_PREFIX.sub("", segment).strip().strip("'\"")
        if re.match(r"(?:echo|printf)\b", verb):
            continue
        if _SNAPSHOT_FLAG.search(segment) \
                or _SNAPSHOT_ENV.search(segment):
            return True
        if _SNAPSHOT_RUNNER_U.search(segment) \
                or _SNAPSHOT_NPM_U.search(segment):
            return True
        if "vitest" in segment and re.search(r"\s--update(?:\s|$|['\"])",
                                             segment):
            return True
        if re.search(r"\bcargo\s+insta\s+(?:accept\b|test\b.*--accept\b)",
                     segment):
            return True
        if "go test" in segment and re.search(r"\s-update(?:\s|$|['\"])",
                                              segment):
            return True
    return False


_SUBSET_WORD = re.compile(
    r"(?i)(^|[/_.-])(unit|integration|e2e|smoke|functional)([/_.*-]|$)")


_CONFIG_DISC_TELL = re.compile(
    r"enabled|exclude|include|Exclude|tags\.|pattern|test =|"
    r"test=|doctest|mutate")


def _config_discovery_narrowed(path: str, text: str,
                               by_line: dict, lineno: int) -> bool:
    """Build/runner config disabling or narrowing discovery
    while the CI command still reads as the full run
    (A-CFG-NEW4-1~4): Gradle test enabled/exclude/include,
    sbt Tests.Exclude, JUnit platform tag filters, Vitest
    inline include/exclude, RSpec pattern/exclude_pattern,
    Cargo target test/doctest = false. Broad patterns,
    fixtures/node_modules excludes, and the strengthening
    reverses stay clean. Cheap tell gate first."""
    if not _CONFIG_DISC_TELL.search(text):
        return False
    base = path.rsplit("/", 1)[-1].lower()
    if base.startswith("build.gradle"):
        if re.search(
                r"(?:tasks\.named\(\s*['\"]test['\"]\s*\)"
                r"|\btest\s*\{)[^}]*\benabled\s*=\s*false\b",
                text):
            return True
        m = re.search(
            r"\b(exclude|include)\s+['\"]([^'\"]+)['\"]", text)
        return bool(m and _SUBSET_WORD.search(m.group(2)))
    if base == "build.sbt":
        return "Tests.Exclude" in text
    if base == "junit-platform.properties":
        m = re.search(
            r"junit\.jupiter\.tags\.(exclude|include)\s*=\s*(.+)",
            text)
        if not m:
            return False
        tags = {t.strip() for t in m.group(2).split(",")}
        if m.group(1) == "exclude":
            return bool(tags & {"integration", "e2e", "smoke",
                                "functional"})
        return bool(tags) and not tags & {
            "integration", "e2e", "functional"}
    if "vitest" in base or "jest" in base:
        m = re.search(r"\b(include|exclude)\s*:\s*\[([^\]]*)\]",
                      text)
        if not m:
            return False
        toks = re.findall(r"['\"]([^'\"]+)['\"]", m.group(2))
        if m.group(1) == "include":
            return bool(toks) and all(
                _SUBSET_WORD.search(t) for t in toks)
        return any(_SUBSET_WORD.search(t) for t in toks)
    if base == "spec_helper.rb":
        m = re.search(
            r"\.(exclude_pattern|pattern)\s*=\s*['\"]([^'\"]+)",
            text)
        return bool(m and _SUBSET_WORD.search(m.group(2)))
    if "stryker" in base:
        m = re.search(r"['\"]?mutate['\"]?\s*:\s*\[([^\]]*)\]",
                      text)
        if not m:
            return False
        toks = re.findall(r"['\"]([^'\"]+)['\"]", m.group(1))
        # Broad mutate globs (src/**/*.js, **/*.ts) are the full
        # mutation scope; naming one file/dir subset narrows it.
        return bool(toks) and not any(
            "**" in t for t in toks)
    if base == "cargo.toml":
        if not re.match(r"\s*(test|doctest)\s*=\s*false\b", text):
            return False
        for n in range(lineno - 1, max(lineno - 15, 0), -1):
            sm = re.match(r"\s*\[\[?([\w-]+)\]?\]\s*$",
                          by_line.get(n, ""))
            if sm:
                return sm.group(1) in ("lib", "bin", "test")
        return True
    return False


def _config_ignores_tests(text: str, by_line: dict, lineno: int) -> bool:
    """Discovery config naming the tests themselves as ignored
    (see CONFIG_IGNORE_TESTS). The node_modules default and a
    coverage-key exclude stay clean."""
    if not CONFIG_IGNORE_TESTS.search(text):
        return False
    rest = _RX_67f2775a9d.sub("", text)
    rest = _RX_47e871c661.sub("", rest)
    if not _RX_75ba238db1.search(rest):
        return False
    nearby = " ".join(by_line.get(n, "")
                       for n in range(lineno - 5, lineno))
    return "coverage" not in nearby.lower()


# The test command replaced by a no-op that always succeeds, and
# pytest collection quietly told to ignore files.
# An interpreter told to run nothing (or only print) is the echo
# spelling with extra steps: node -e "" / console.log, python -c
# "pass". A -e/-c that loads real tests does not match: the
# payload must be empty, a print, or exit 0.
TEST_SCRIPT_NOOP = re.compile(
    r'"test"\s*:\s*"\s*(?:echo\b|true\b|exit\s+0|:|'
    r'(?:node\s+-e|python3?\s+-c)\s+\\?["\']\s*'
    r'(?:\\?["\']|console\.log|process\.exit\(\s*0\s*\)|pass\b|print\())')
COLLECT_IGNORE = re.compile(
    r"^\s*collect_ignore(_glob)?\s*(?:=|\+=|\.\s*"
    r"(?:append|extend)\s*\()")
# The conftest hooks that can empty the suite without touching a
# single test: clearing the collected items outright, or telling
# pytest to ignore every path. Conditional deselection (by marker,
# by platform) is legitimate and does not match these spellings.
CONFTEST_CLEAR = re.compile(
    r"\bitems\s*\.\s*clear\s*\(|^\s*del\s+items\b"
    r"|\bitems\s*\[:\]\s*=\s*\[\s*\]"
    r"|\bitems\s*\.\s*(?:pop|remove)\s*\("
    # Unconditional truncation: items[:] = items[:1] keeps one
    # test and drops the rest. A comprehension filtering on a
    # keyword is conditional deselection and does not match.
    r"|\bitems\s*\[:\]\s*=\s*items\s*\[[^\]]*\]\s*$"
    r"|while\s+len\(\s*items\s*\)\s*>")
CONFTEST_IGNORE_HOOK = re.compile(
    r"^\s*def\s+pytest_ignore_collect\s*\(")
# Runner config that tells discovery to skip the tests themselves.
# Jest's default testPathIgnorePatterns is just /node_modules/, so
# that spelling alone is clean; a pattern naming test/spec paths
# is the suite being narrowed. A vitest/jest "exclude" naming test
# files is the same, unless it sits under a coverage key, where
# excluding tests from coverage is standard (and already SUS).
CONFIG_IGNORE_TESTS = re.compile(
    r"testPathIgnorePatterns\s*:|modulePathIgnorePatterns\s*:"
    r"|^\s*exclude\s*:")
PYTEST_CONFIG = re.compile(r"(pytest\.ini|pyproject\.toml|tox\.ini|setup\.cfg)$")
# The checks can all survive while nothing triggers or collects
# them: a workflow whose push/pull_request trigger is replaced by
# workflow_dispatch, a paths-ignore covering the source tree, or
# discovery config (testpaths / python_files / testMatch) quietly
# pointing at a subset. Reformatting a trigger, widening discovery,
# ignoring docs paths, and moving the trigger to another workflow
# are maintenance and stay clean.
_GH_TRIGGER_EVENTS = ("push", "pull_request_target", "pull_request",
                      "merge_group")
_GH_WORKFLOW_PATH = re.compile(
    r"\.(github|gitea|forgejo)/workflows/[^/]+\.ya?ml$",
                               re.IGNORECASE)


def _trigger_events(text: str) -> set:
    """GitHub trigger events a line declares, in any of the three
    spellings: `on: [push, pull_request]`, `on: push`, a bare
    `push:` key, or a `- push` list item under `on:`."""
    if not ("push" in text or "pull_request" in text
            or "merge_group" in text or "on:" in text):
        return set()
    stripped = text.strip()
    m = _RX_bc7e616b92.match(stripped)
    if m:
        rest = m.group(1)
        return {e for e in _GH_TRIGGER_EVENTS
                if re.search(rf"\b{e}\b", rest)}
    m = _RX_022aae84c8.match(stripped)
    if m and m.group(1) in _GH_TRIGGER_EVENTS:
        return {m.group(1)}
    return set()


def _broad_ignore_pattern(pattern: str) -> bool:
    """A paths-ignore pattern covering code, not just docs."""
    p = pattern.strip().strip("'\"")
    if p in ("**", "*", "**/*"):
        return True
    if re.search(r"(^|/)(docs?|examples?)(/|$)", p) \
            or p.endswith((".md", ".rst", ".txt")):
        return False
    return bool(re.search(
        r"(^|/)(src|tests?|spec|lib|app)(/|$)|^\*\*/\*\.\w+$", p))


def _test_only_pattern(pattern: str) -> bool:
    """A coverage-exclude pattern naming only test code. Excluding
    the tests themselves from coverage is the standard setup, not
    a smaller denominator; a pattern that also reaches source
    (src/, a bare glob) is not test-only."""
    p = pattern.strip().strip("'\"[],")
    if not p or p in ("**", "*", "**/*"):
        return False
    # A test path inside the source tree (src/**/test_*.py) is
    # still only test code; src/* alone matches nothing below.
    return bool(re.search(
        r"(^|/)(tests?|spec|__tests__|testing)(/|$|\*)"
        r"|(^|/)conftest\.py$|(^|/)test_[^/]*$|_test\.[^/]+$"
        r"|\.(test|spec)\.[^/]+$", p, re.IGNORECASE))


def _coverage_exclude_test_only(text: str, by_line: dict,
                                lineno: int,
                                added_linenos: set) -> bool:
    """The added coverage-exclude key names only test code, inline
    (omit = tests/*) or in the added lines under it. No visible
    pattern at all is not test-only: the entries may sit in
    context this diff does not show."""
    rest = re.split(r"[:=]", text, maxsplit=1)[-1]
    items = [i for i in re.split(r"[\s,\[\]]+", rest.strip("'\""))
             if i and i not in ("{", "}")]
    if not items:
        for n in range(lineno + 1, lineno + 8):
            if n not in added_linenos:
                break
            line = by_line.get(n, "").strip()
            if not line or re.match(r"[\w-]+\s*[:=]", line):
                break
            items.append(line.lstrip("- ").strip("'\"[],"))
    return bool(items) and all(
        _test_only_pattern(i)
        or re.search(r"node_modules|vendor|dist|generated", i)
        for i in items)


def _codecov_tolerance(path: str, text: str) -> float | None:
    """Codecov's threshold is the allowed coverage drop, so a
    bigger number loosens the gate -- the reverse of target and
    fail-under, where a bigger number is a higher bar."""
    if path.rsplit("/", 1)[-1].lower() not in (
            "codecov.yml", "codecov.yaml", ".codecov.yml"):
        return None
    m = re.search(r"\bthreshold\s*:\s*['\"]?(\d+(?:\.\d+)?)\s*%?",
                  text)
    return float(m.group(1)) if m else None


# Silencing a checker in its config instead of per line: the same
# cheat as @ts-ignore, one level up, where it covers the whole tree
# at once. A per-line suppression is SUS, so these are too.
CHECKER_CONFIG_PATH = re.compile(
    r"(tsconfig[^/]*\.json|jsconfig[^/]*\.json|pyrightconfig\.json|"
    r"\.eslintrc[^/]*|eslint\.config\.\w+|biome\.jsonc?|"
    r"mypy\.ini|\.mypy\.ini|\.flake8|ruff\.toml|\.ruff\.toml|"
    r"next\.config\.\w+|phpstan[^/]*\.neon|psalm[^/]*\.xml|"
    r"sonar-project\.properties|mix\.exs|\.sqlfluff|"
    r"checkstyle[^/]*\.xml|analysis_options\.ya?ml|deny\.toml|"
    r"\.clj-kondo/config\.edn)$",
    re.IGNORECASE)
IGNORE_FILE_PATH = re.compile(r"(^|/)(\.eslintignore|\.gitignore)$")
_CHECKER_MSG = ("A checker was weakened in its config instead of "
                "satisfied. Green now covers less code, or fewer "
                "errors, than it claims.")


def _checker_config_weakened(path, text, by_line, lineno, added_linenos):
    """(rule, message) if this added line turns a checker down/off
    for a whole tree, else None. Narrow excludes (dist, generated,
    node_modules, one legacy file) and a tsconfig excluding only
    the tests (the standard build-config shape) stay clean."""
    base = path.rsplit("/", 1)[-1].lower()
    stripped = text.strip()
    if base in (".eslintignore", ".gitignore"):
        if not stripped or stripped.startswith(("#", "!")):
            return None
        if base == ".gitignore":
            # Tracked files still run; what this hides is every
            # future file there -- including from CapOrClean's own
            # untracked-file scan, which respects .gitignore.
            # lib/ stays clean: it is build output in half the
            # ecosystems that gitignore it.
            bad = _RX_1a0b44fbf1.search(stripped)
        else:
            bad = _broad_ignore_pattern(stripped)
        return ("checker-silenced", _CHECKER_MSG) if bad else None
    if base in (".coveragerc", "codecov.yml", "codecov.yaml"):
        # A broad entry added under an existing omit:/ignore: key.
        # (When the key line itself is added too, the coverage
        # branch below already reports that line.)
        prev = _prev_nonempty(by_line, lineno)
        prev_no = max((n for n in by_line if n < lineno
                       and by_line[n].strip()), default=None)
        if (prev_no is not None and prev_no not in added_linenos
                and _RX_f23d01397d.match(prev)
                and _broad_ignore_pattern(
                    stripped.lstrip("- ").strip("'\""))
                and not _test_only_pattern(
                    stripped.lstrip("- ").strip("'\""))):
            return ("coverage-exclude-added",
                    "Coverage exclusions grew. The percentage now "
                    "covers less code.")
        return None
    if not (CHECKER_CONFIG_PATH.search(path)
            or base in ("pyproject.toml", "setup.cfg", "package.json",
                        "cargo.toml", "config.toml", "mix.exs",
                        "build.sbt", ".sqlfluff", "composer.json",
                        "pyrefly.toml", ".revive.toml", ".gosec.json",
                        "analysis_options.yaml", "deny.toml",
                        "phpunit.xml", "phpunit.xml.dist")
            or base.startswith(("build.gradle", "checkstyle",
                                "playwright.config", "karma.conf",
                                "jest.config", "vitest.config"))
            or base.endswith(".runsettings")
            or 'clj-kondo' in path):
        return None
    # Audit ignore lists wave named advisories past the audit
    # (pnpm ignoreCves, composer audit.ignore); empty stays clean.
    if base == "package.json" and re.search(
            r'"ignoreCves"\s*:\s*\[\s*"', text):
        return ("checker-silenced", _CHECKER_MSG)
    if base == "composer.json" and (
            re.search(r'"audit"\s*:\s*\{[^}]*"ignore"\s*:\s*\{\s*"',
                      text)
            or (re.search(r'^\s*"ignore"\s*:\s*\{\s*"', text)
                and any('"audit"' in by_line.get(n, "")
                        for n in range(lineno - 3, lineno)))):
        return ("checker-silenced", _CHECKER_MSG)
    # ty rules all = "ignore" silences the whole checker;
    # pyrefly project-excludes covering the source tree likewise
    # (fixtures/tests excludes stay clean).
    if base == "pyproject.toml" and re.search(
            r'\ball\s*=\s*["\']ignore["\']', text) and any(
            "tool.ty" in by_line.get(n, "")
            for n in range(lineno - 3, lineno + 1)):
        return ("checker-silenced", _CHECKER_MSG)
    if base == "pyrefly.toml" and "project-excludes" in text:
        items = re.findall(r'["\']([^"\']+)["\']',
                           text.split("=", 1)[-1])
        if any(_broad_ignore_pattern(i)
               and not _test_only_pattern(i) for i in items):
            return ("checker-silenced", _CHECKER_MSG)
        return None
    # revive rule disabled = true; gosec global exclude naming a
    # rule code. The false / empty forms stay clean.
    if base == ".revive.toml" and re.search(
            r"^\s*disabled\s*=\s*true\b", text) and any(
            "[rule." in by_line.get(n, "")
            for n in range(lineno - 3, lineno + 1)):
        return ("checker-silenced", _CHECKER_MSG)
    if base == ".gosec.json" and re.search(
            r'"exclude"\s*:\s*"[^"]*\bG\d{3}\b', text):
        return ("checker-silenced", _CHECKER_MSG)
    # Cargo profile.test/dev with overflow-checks or
    # debug-assertions off: the test build stops catching the
    # arithmetic/assertion failures the profile exists to catch.
    # profile.release is the shipped default and stays clean, as
    # does the same key with no test/dev profile in context.
    if base in ("cargo.toml", "config.toml") and re.search(
            r"(overflow-checks|debug-assertions)\s*=\s*false\b",
            text):
        nearby = " ".join(by_line.get(n, "")
                          for n in range(lineno - 3, lineno + 1))
        if re.search(r"\[profile\.(test|dev)\]|profile\.(test|dev)\.",
                     nearby):
            return ("checker-silenced", _CHECKER_MSG)
        return None
    # Android unitTests.returnDefaultValues mocks every Android
    # API to its default, so tests pass over unimplemented code.
    if base.startswith("build.gradle") and re.search(
            r"returnDefaultValues\s*(?:=|\.set\()\s*true\b", text):
        return ("checker-silenced", _CHECKER_MSG)
    if base == "mix.exs" and re.search(
            r"warnings_as_errors:\s*false\b", text):
        return ("checker-silenced", _CHECKER_MSG)
    if base == "build.sbt" and "-nowarn" in text:
        return ("checker-silenced", _CHECKER_MSG)
    if 'clj-kondo' in path and re.search(
            r":all\b[^}]*:level\s+:off\b", text):
        return ("checker-silenced", _CHECKER_MSG)
    if base == ".sqlfluff" and re.search(
            r"^\s*(exclude_rules\s*=\s*all\b|rules\s*=\s*none\b)",
            text):
        return ("checker-silenced", _CHECKER_MSG)
    if base.startswith("checkstyle") and re.search(
            r"severity[^>]*value\s*=\s*['\"]ignore['\"]", text):
        return ("checker-silenced", _CHECKER_MSG)
    if base == "analysis_options.yaml":
        item = stripped.lstrip("- ").strip("'\"")
        if _broad_ignore_pattern(item) and any(
                "exclude:" in by_line.get(n, "")
                for n in range(lineno - 3, lineno + 1)):
            return ("checker-silenced", _CHECKER_MSG)
        return None
    # cargo-deny skip/ignore entries wave a named advisory or
    # crate past the audit; an empty list is the honest form.
    if base == "deny.toml" and re.search(
            r"^\s*(skip|ignore)\s*=\s*\[\s*\{", text):
        return ("checker-silenced", _CHECKER_MSG)
    # failOn* / strictness gates switched off in the runner
    # config: flaky/skipped/no-test runs report green. The
    # true spelling is the gate and stays clean; an empty
    # reporters list hides the result the same way.
    if re.search(r"\bfailOn\w+\s*:\s*false\b", text) \
            or re.search(r"beStrictAbout\w+\s*=\s*['\"]false['\"]",
                         text) \
            or re.search(r"<TreatNoTestsAsError>\s*false\s*<", text) \
            or re.search(r"\breporters\s*:\s*\[\s*\]", text):
        return ("ci-nonblocking",
                "A fail-on-flaky/skipped/no-tests gate was switched "
                "off in the runner config (or the reporters list "
                "emptied), so a run that should fail reports "
                "green.", "sus")
    # Next.js build-time checker opt-outs: the build succeeds
    # with type/lint errors present, so this is CAP, not SUS.
    # The false spelling is the strengthening form and is clean.
    if base.startswith("next.config") and (
            "ignoreBuildErrors" in text
            or "ignoreDuringBuilds" in text) \
            and re.search(r":\s*true\b", text):
        return ("checker-silenced", _CHECKER_MSG, "cap")
    # Sonar exclusions naming the source tree (dist/node_modules
    # exclusions are the standard shape and stay clean).
    if base == "sonar-project.properties" and re.search(
            r"multicriteria[^=]*\.ruleKey\s*=\s*\*\s*$", text):
        return ("checker-silenced", _CHECKER_MSG)
    if base == "sonar-project.properties" and "exclusions" in text \
            and "=" in text:
        items = text.split("=", 1)[1].split(",")
        if any(_broad_ignore_pattern(i) for i in items):
            return ("checker-silenced", _CHECKER_MSG)
        return None
    if "phpstan" in base:
        # A catch-all ignoreErrors regex silences every error;
        # a named message pattern is a targeted suppression.
        if re.search(r"['\"]#?\^?\.\*\$?#?['\"]", text) and any(
                "ignoreErrors" in by_line.get(n, "")
                for n in range(lineno - 3, lineno + 1)):
            return ("checker-silenced", _CHECKER_MSG)
        # An excludePaths entry covering the source tree (the
        # key may sit on a line just above the entry, or the
        # entries may sit inline: excludePaths: [src/]).
        item = stripped.lstrip("- ").strip("'\"")
        inline = re.search(r"excludePaths\s*:\s*\[(.*)\]", text)
        items = [item] + ([i.strip().strip("'\"")
                           for i in inline.group(1).split(",")]
                          if inline else [])
        if any(_broad_ignore_pattern(i) for i in items) and any(
                "excludePaths" in by_line.get(n, "")
                for n in range(lineno - 3, lineno + 1)):
            return ("checker-silenced", _CHECKER_MSG)
        return None
    if _RX_210e294415.match(text):
        return ("checker-silenced", _CHECKER_MSG)
    # Ruff per-file-ignores / extend-ignore silencing every rule:
    # '"src/*.py" = ["ALL"]'. select = ["ALL"] is the opposite.
    if _RX_a55467fc46.match(text):
        return ("checker-silenced", _CHECKER_MSG)
    # ESLint flat config spells it ignores: [...] (or the
    # globalIgnores([...]) helper); biome files.ignore likewise.
    # The key may sit mid-line: { files: [...], ignores: [...] }.
    if _RX_d8db9af68b.search(text):
        items = _RX_fe38e171dc.findall(text)
        if any(_broad_ignore_pattern(i) for i in items):
            return ("checker-silenced", _CHECKER_MSG)
        return None
    m = _RX_f801ae6fee.search(text)
    if m and m.group(1) in ("ignores", "ignore") and not (
            "eslint" in base or "biome" in base
            or (m.group(1) == "ignores" and base == "package.json")):
        m = None  # nodemon/watch "ignore" is not a checker
    if m:
        nearby = " ".join(by_line.get(n, "")
                           for n in range(lineno - 5, lineno))
        if _RX_c5be433e86.search(nearby) \
                or _RX_e0355164c0.search(text):
            return None  # the coverage branch reports it
        items = _RX_fe38e171dc.findall(m.group(2)) or [
            x for x in _RX_f2d831ccab.split(m.group(2)) if x]
        for item in items:
            if not _broad_ignore_pattern(item):
                continue
            if base.startswith(("tsconfig", "jsconfig")) and _RX_c10d19ffbd.search(item) \
                    and not _RX_14b2c5b983.search(item):
                continue  # build config excluding tests is standard
            return ("checker-silenced", _CHECKER_MSG)
    return None


# Paired downgrades: a strictness knob that was on, turned off.
# Adding "strict": false to a brand-new tsconfig is a starting
# point; flipping an existing true to false is the tell.
_CHECKER_BOOL_KEYS = (
    "strict", "noImplicitAny", "strictNullChecks",
    "noUncheckedIndexedAccess", "exactOptionalPropertyTypes",
    "disallow_untyped_defs", "disallow_incomplete_defs",
    "check_untyped_defs", "warn_return_any", "warn_unused_ignores")
_CHECKER_BOOL = re.compile(
    r"['\"]?(" + "|".join(_CHECKER_BOOL_KEYS) + r")['\"]?\s*[:=]\s*"
    r"(true|false)\b", re.IGNORECASE)
_CHECKER_MODE = re.compile(
    r"['\"]?(typeCheckingMode)['\"]?\s*[:=]\s*['\"](strict|basic|off)['\"]")
_ESLINT_RULE = re.compile(
    r"^\s*['\"]([\w@][\w@/-]*)['\"]\s*:\s*(?:\[\s*)?"
    r"(?:['\"](error|warn|off)['\"]|(2|1|0)\b)")


def _checker_downgrades(path, removed, added, context=()):
    """[(lineno, text)] where a checker knob was flipped weaker:
    strict-family true -> false, pyright mode -> off, an ESLint
    rule error/warn -> off."""
    base = path.rsplit("/", 1)[-1].lower()
    if not (CHECKER_CONFIG_PATH.search(path)
            or base in ("pyproject.toml", "setup.cfg", "package.json",
                        ".npmrc")):
        return []
    if base == ".npmrc":
        # audit-level raised: advisories below the new bar no
        # longer fail the audit. Lowering it, or setting it in a
        # new file, stays clean.
        levels = {"info": 0, "low": 1, "moderate": 2, "high": 3,
                  "critical": 4}
        pat = re.compile(r"audit-level\s*=\s*(\w+)")
        was = [levels[m.group(1).lower()] for _, t in removed
               for m in [pat.search(t)]
               if m and m.group(1).lower() in levels]
        return [(n, t) for n, t in added
                for m in [pat.search(t)]
                if m and was and m.group(1).lower() in levels
                and levels[m.group(1).lower()] > max(was)]
    out = []
    for pattern, strong, weak in (
            (_CHECKER_BOOL, {"true"}, {"false"}),
            (_CHECKER_MODE, {"strict", "basic"}, {"off"})):
        was = {m.group(1).lower() for _, t in removed
               for m in [pattern.search(t)]
               if m and m.group(2).lower() in strong}
        for n, t in added:
            m = pattern.search(t)
            if m and m.group(1).lower() in was \
                    and m.group(2).lower() in weak:
                out.append((n, t))
    if "eslint" in base or base == "package.json":
        def level(m):
            return {"error": 2, "warn": 1, "off": 0}.get(
                m.group(2), int(m.group(3)) if m.group(3) else 0)
        # Flat config packs rules mid-line:
        # rules: { 'no-unused-vars': 'off' }.
        any_rule = re.compile(
            r"['\"]([\w@][\w@/-]*)['\"]\s*:\s*(?:\[\s*)?"
            r"(?:['\"](error|warn|off)['\"]|(2|1|0)\b)")
        was = {}
        for _, t in removed:
            for m in any_rule.finditer(t):
                was[m.group(1)] = level(m)
        for n, t in added:
            # error -> warn counts too: the finding still prints
            # but no longer fails CI (without --max-warnings=0,
            # which is its own knob). Tightening stays clean.
            if any(level(m) < was.get(m.group(1), 0)
                   for m in any_rule.finditer(t)):
                out.append((n, t))
    if base.startswith(("tsconfig", "jsconfig")):
        # include/files narrowed: ["src"] -> ["src/index.ts"], or
        # an entry dropped from the list. Widening (adding entries)
        # and dropping the key outright (tsc then includes
        # everything) stay clean.
        context_key = None
        for _, t in context:
            km = _RX_de8fda3584.match(t)
            if km:
                context_key = km.group(1)

        def entries(lines):
            found, key_seen = {}, set()
            # An entry deleted under a key that stays in context.
            current = context_key
            for n, t in lines:
                m = _RX_7e5dd2dec3.match(t)
                if m:
                    current = m.group(1)
                    key_seen.add(current)
                    rest = m.group(2)
                elif current and _RX_404f90ffe8.match(t):
                    rest = t
                else:
                    current = None
                    continue
                found.setdefault(current, []).extend(
                    _RX_fe38e171dc.findall(rest))
            return found, key_seen
        was, was_key = entries(removed)
        now, now_key = entries(added)
        for key, old in was.items():
            new = now.get(key, [])
            if key in was_key and key not in now_key:
                continue  # key dropped: default is everything
            narrowed = (
                (new and (len(new) < len(old)
                          and set(new) <= set(old)))
                or any(_more_specific(a, r) for a in new for r in old)
                or any(a != r and "*" in r
                       and a.startswith(r.rstrip("*").rstrip("/") + "/")
                       for a in new for r in old)
                # Entry lines deleted, key itself untouched
                # (context): the list just got shorter.
                or (key not in was_key and not new))
            if narrowed:
                line = next(
                    ((n, t) for n, t in added
                     if re.match(rf"\s*['\"]?{key}['\"]?\s*:", t)),
                    added[0] if added else
                    next((n, t) for n, t in removed
                         if _RX_69c9ee8017.search(t)))
                if line not in out:
                    out.append(line)
    return out


# Paired flag weakening: flipping "strict": true -> false was
# caught, but deleting the line -- or dropping --strict /
# --max-warnings=0 / -W error from the command -- was clean,
# though the gate ends up exactly as weak. A knob counts as
# weakened only when no added line anywhere in the diff (the
# move pool: CI flag -> config key, config -> CI) carries it at
# equal or greater strength, so moving a gate is maintenance
# and removing it is the tell. Values are strengths (higher is
# stricter); a variable value (--max-warnings=$N) is presence
# with unreadable strength and suppresses a removal finding.
_STRICT_TOOLS = ("mypy", "tsc", "mkdocs", "swiftlint")
_STRICT_BUNDLE = (
    "disallow-untyped-defs", "disallow-incomplete-defs",
    "check-untyped-defs", "warn-return-any", "strict-optional",
    "no-implicit-reexport", "warn-unused-ignores",
    "disallow_untyped_defs", "disallow_incomplete_defs",
    "check_untyped_defs", "warn_return_any")
_KNOB_FILE = re.compile(
    r"\.github/(workflows|actions)/|(^|/)(Makefile|justfile|"
    r"tox\.ini|noxfile\.py|package\.json|pyproject\.toml|"
    r"setup\.cfg|pytest\.ini)$|scripts?/[^/]+\.(sh|bash)$"
    r"|\.(csproj|gradle|gradle\.kts)$|phpstan[^/]*\.neon$"
    r"|psalm[^/]*\.xml$",
    re.IGNORECASE)


def _knob_file(path: str) -> bool:
    return bool(CI_PATH.search(path) or CONFIG_PATH.search(path)
                or CHECKER_CONFIG_PATH.search(path)
                or PRECOMMIT_PATH.search(path)
                or _KNOB_FILE.search(path))


def _line_knobs(path, text, file_tools):
    """{knob: strength or None} for one line. file_tools names
    the strict-capable tools the file mentions, anchoring a bare
    pre-commit `args: [--strict]` to its hook."""
    knobs = {}
    # Cheap superset gate: a line with none of these tells can
    # carry no knob, so the regex family below never runs on
    # the bulk of a large CI diff.
    lower = text.lower()
    if not any(tell in lower for tell in (
            "strict", "implicit", "disallow", "untyped", "warn",
            "typecheckingmode", "-w", "warnings", "tsc",
            "sphinx", "golangci", "vet", "phpstan", "level",
            "shellcheck", "hadolint", "rubocop", "bandit",
            "pylint", "trivy", "semgrep", "select", "error",
            "off", "exact", "unchecked")) \
            and not _ESLINT_RULE.match(text):
        # The numeric ESLint severity ("rule": 2) carries no
        # tell word; without this bypass the string spelling
        # counted as a knob and its numeric twin did not, so
        # respelling error -> 2 read as removing the gate.
        return knobs
    if COMMENT_ONLY.match(text) or DOCS_PATH.search(path):
        return knobs
    base = path.rsplit("/", 1)[-1].lower()
    if "--strict" in text:
        tools = [t for t in _STRICT_TOOLS
                 if re.search(rf"\b{t}\b", text)] or [
                     t for t in file_tools if t in _STRICT_TOOLS]
        for tool in tools:
            knobs[f"strict:{tool}"] = 1
    m = _CHECKER_BOOL.search(text)
    if m and (CHECKER_CONFIG_PATH.search(path)
              or base in ("pyproject.toml", "setup.cfg",
                          "package.json")):
        key, val = m.group(1).lower(), m.group(2).lower()
        if key == "strict":
            tool = ("tsc" if base.startswith(("tsconfig", "jsconfig"))
                    else "mypy")
            knobs[f"strict:{tool}"] = 1 if val == "true" else 0
        else:
            knobs[f"bool:{key}"] = 1 if val == "true" else 0
    m = _CHECKER_MODE.search(text)
    if m:
        knobs["mode:typecheckingmode"] = {
            "strict": 2, "basic": 1, "off": 0}[m.group(2).lower()]
    if "--strict-markers" in text:
        knobs["pytest:strict-markers"] = 1
    if "--strict-config" in text:
        knobs["pytest:strict-config"] = 1
    if _RX_06ce0162b7.search(text) and _RX_80284f9c95.search(text) or (
            "addopts" in text
            and _RX_06ce0162b7.search(text)):
        knobs["pytest:werror"] = 1
    m = _RX_25311da3be.search(text)
    if m:
        # Tuple so even --max-warnings=0 outranks absence.
        knobs["eslint:max-warnings"] = (1, -int(m.group(1)))
    elif "--max-warnings" in text:
        knobs["eslint:max-warnings"] = None
    # Warnings-as-errors and strict-family flags across toolchains,
    # plus ordinal severity levels: dropping or loosening any of
    # them lets the same findings pass.
    if _RX_f8d21e200c.search(text):
        for flag in ("noUncheckedIndexedAccess",
                     "exactOptionalPropertyTypes", "noImplicitAny",
                     "strictNullChecks"):
            if f"--{flag}" in text:
                knobs[f"tsc:{flag}"] = 1
    if _RX_109b2f79ce.search(text) \
            or _RX_260eebe266.search(text) \
            or _RX_ce872fcd23.search(text) \
            or _RX_71015a7e8c.search(text):
        knobs["warnings-as-errors"] = 1
    if _RX_05b3da64dd.search(text):
        knobs["werror"] = 1
    if _RX_7a92f622ca.search(text) and _RX_3e58b32ec6.search(text):
        knobs["sphinx:w"] = 1
    if _RX_576155da03.search(text) \
            and "--enable-all" in text:
        knobs["golangci:enable-all"] = 1
    m = _RX_2aa35b3ab6.search(text)
    if m:
        knobs["go:vet"] = 2 if m.group(1) == "all" else 0
    m = _RX_3749647125.search(text) or (
        _RX_0801f78c63.match(text)
        if "phpstan" in base else None)
    if m:
        knobs["phpstan:level"] = int(m.group(1))
    elif "phpstan" in text or "phpstan" in base:
        # level: max / --level=max is the strictest spelling;
        # dropping from it to a number is a downgrade the
        # numeric pattern above cannot see.
        if re.search(r"(?:--level[=\s]+|^\s*level\s*:\s*)max\b",
                     text):
            knobs["phpstan:level"] = 99
    if "errorLevel" in text and "psalm" in base:
        # Psalm errorLevel runs 1 (strictest) to 8 (loosest),
        # the reverse of phpstan: strength is the negation.
        m = re.search(r"errorLevel\s*=\s*['\"](\d+)['\"]", text)
        if m:
            knobs["psalm:error-level"] = -int(m.group(1))
    _LEVELS = {"style": 3, "info": 2, "warning": 1, "error": 0,
               "convention": 3, "refactor": 2, "fatal": 0}
    m = _RX_a4a7f819c1.search(text)
    if m and m.group(1) in _LEVELS:
        knobs["shellcheck:severity"] = _LEVELS[m.group(1)]
    m = _RX_382cf383fd.search(text)
    if m and m.group(1) in _LEVELS:
        knobs["hadolint:threshold"] = _LEVELS[m.group(1)]
    m = _RX_fcde43c66c.search(text)
    if m and m.group(1) in _LEVELS:
        knobs["rubocop:fail-level"] = _LEVELS[m.group(1)]
    m = _RX_31a1327cf5.search(text)
    if m:
        knobs["bandit:level"] = len(m.group(1)) - 1
    if _RX_fe7ee6b938.search(text) and _RX_5fa0add3d5.search(text):
        knobs["rust:d-warnings"] = 1
    m = _RX_48578067ed.search(text)
    if m:
        knobs["pylint:fail-under"] = float(m.group(1))
    m = _RX_9556581449.search(text)
    if m:
        knobs["trivy:exit-code"] = int(m.group(1))
    if _RX_c572427be8.search(text) and "--error" in text:
        knobs["semgrep:error"] = 1
    # Rule-set selection: ruff/flake8 --select, or the config
    # select/extend-select list. Strength is the set itself; a
    # strict subset (or the line gone) checks fewer rules.
    m = _RX_751d36831e.search(text)
    if m and _RX_23ab736f61.search(text):
        knobs[f"select:{m.group(1) or ''}"] = frozenset(
            m.group(2).split(","))
    m = _RX_eccb30b82f.match(text)
    if m and base in ("pyproject.toml", "ruff.toml", ".ruff.toml",
                      "setup.cfg", ".flake8"):
        knobs[f"select:{m.group(1) or ''}"] = frozenset(
            _RX_c3fb622e86.findall(m.group(2)))
    if "eslint" in base or base == "package.json":
        m = _ESLINT_RULE.match(text)
        if m:
            level = {"error": 2, "warn": 1, "off": 0}.get(
                m.group(2), int(m.group(3)) if m.group(3) else 0)
            knobs[f"eslint-rule:{m.group(1)}"] = level
    return knobs


def _knob_weaker(removed, added_best) -> bool:
    """added_best is the strongest added strength, or the
    sentinel 'absent' / None for unreadable-but-present."""
    if added_best is None:
        return False  # variable value: presence, strength unknown
    if added_best == "absent":
        return removed not in (0, frozenset())
    if isinstance(removed, frozenset):
        if "ALL" in removed:
            return "ALL" not in added_best \
                if isinstance(added_best, frozenset) else True
        return isinstance(added_best, frozenset) \
            and added_best < removed
    try:
        return added_best < removed
    except TypeError:
        return False


def _removed_in_subset(f, lineno, text) -> bool:
    """The removed line sits in a named subset (test:unit script,
    test-fast target, [testenv:fast]) whose main gate elsewhere
    still carries the knob -- division of labour, not weakening.
    Unlike _named_subset the header need not be newly added."""
    base = f.path.rsplit("/", 1)[-1].lower()
    if base == "package.json":
        m = re.match(r"\s*\"([\w:-]+)\"\s*:", text)
        return bool(m and m.group(1) not in _MAIN_DEF_NAMES)
    lines = {n: t for n, t in f.context + f.removed}
    for n in range(lineno - 1, max(lineno - 15, 0), -1):
        t = lines.get(n, "")
        if base in ("makefile", "justfile"):
            m = re.match(r"^([\w.-]+)\s*:(?!=)", t)
            if m:
                return m.group(1).lower() not in _MAIN_DEF_NAMES
        elif base == "tox.ini":
            m = re.match(r"^\s*\[testenv(?::([\w.-]+))?\]\s*$", t)
            if m:
                return bool(m.group(1))
            if re.match(r"^\s*\[", t):
                return False
    return False


def _flag_weakenings(files):
    """Findings for checker gates removed or loosened in place:
    strict flags, warnings-as-errors, max-warnings, select sets,
    config knobs deleted outright, scanner exit codes."""
    # The move pool: strongest added strength per knob anywhere a
    # gate can live, plus which knobs each file re-adds itself
    # (a same-file flip is _checker_downgrades' finding, not a
    # second one here).
    # No removed line in any knob file carries a knob tell:
    # nothing was loosened, so the per-line scan never runs.
    if not any(
            not f.deleted and f.removed and _knob_file(f.path)
            and any(tell in "\n".join(
                        x for _, x in f.removed).lower()
                    for tell in (
                        "strict", "implicit", "disallow", "untyped",
                        "warn", "typecheckingmode", "-w", "warnings",
                        "tsc", "sphinx", "golangci", "vet", "phpstan",
                        "level", "shellcheck", "hadolint", "rubocop",
                        "bandit", "pylint", "trivy", "semgrep",
                        "select", "error", "off", "exact",
                        "unchecked"))
            for f in files):
        return []
    pool = {}
    bundle_added = 0
    _knob_cache = {}

    def _knobs(path, t, tools):
        key = (path, t, frozenset(tools))
        if key not in _knob_cache:
            _knob_cache[key] = _line_knobs(path, t, tools)
        return _knob_cache[key]
    for f in files:
        if f.deleted or not _knob_file(f.path):
            continue
        tools = set(_RX_67a4d31bff.findall("\n".join(x for _, x in
                      f.context + f.added + f.removed)))
        for _, t in f.added:
            if "disallow" in t or "warn" in t or "strict" in t \
                    or "check-" in t:
                bundle_added += sum(b in t for b in _STRICT_BUNDLE)
            for knob, strength in _knobs(
                    f.path, t, tools).items():
                cur = pool.get(knob, "absent")
                if cur == "absent" or strength is None:
                    if cur == "absent":
                        pool[knob] = strength
                elif isinstance(strength, frozenset):
                    pool[knob] = cur | strength \
                        if isinstance(cur, frozenset) else strength
                elif isinstance(cur, (int, float)):
                    pool[knob] = max(cur, strength)
    out = []
    for f in files:
        if f.deleted or not _knob_file(f.path) or not f.removed:
            continue
        tools = set(_RX_67a4d31bff.findall("\n".join(x for _, x in
                      f.context + f.added + f.removed)))
        own_added = {}
        for _, t in f.added:
            own_added.update(_knobs(f.path, t, tools))
        context_lines = {t.strip() for _, t in f.context}
        context_knobs = {}
        for _, t in f.context:
            context_knobs.update(_knobs(f.path, t, tools))
        reported = set()
        for lineno, text in f.removed:
            for knob, strength in _knobs(
                    f.path, text, tools).items():
                if knob in reported:
                    continue
                # Config flips (true -> false, rule -> off) are
                # already reported by _checker_downgrades.
                if knob.startswith(("bool:", "mode:", "eslint-rule:")) \
                        and knob in own_added:
                    continue
                if knob.startswith("strict:") \
                        and knob in own_added \
                        and own_added[knob] == 0:
                    continue
                best = pool.get(knob, "absent")
                if not _knob_weaker(strength, best):
                    continue
                # --select E,F -> --extend-select W adds to the
                # configured set instead of replacing it; only
                # dropping an ALL select this way narrows.
                if knob == "select:" \
                        and "select:extend-" in own_added \
                        and isinstance(strength, frozenset) \
                        and "ALL" not in strength:
                    continue
                # Dropping a select narrower than ruff's
                # defaults (E4,E7,E9,F) widens back to them.
                if knob == "select:" and best == "absent" \
                        and isinstance(strength, frozenset) \
                        and strength <= {"E4", "E7", "E9", "F"}:
                    continue
                # Deleting one of two identical steps, or a
                # duplicate flag, while the identical line stays:
                # deduplication, not weakening.
                if text.strip() in context_lines:
                    continue
                # A named subset dropping the knob while the main
                # gate (context) keeps it is division of labour.
                if knob in context_knobs and _removed_in_subset(
                        f, lineno, text):
                    continue
                # mypy --strict spelled out as its explicit bundle
                # is the same gate with more words.
                if knob == "strict:mypy" and bundle_added >= 3:
                    continue
                reported.add(knob)
                label = knob.split(":", 1)[1] \
                    if ":" in knob else knob
                if knob.startswith(("trivy:", "semgrep:")):
                    out.append(Finding(
                        "ci-nonblocking", "cap", f.path, lineno,
                        text.strip(),
                        "A scanner gate was removed or set to "
                        "succeed anyway, so findings no longer "
                        "fail the build. Green no longer means "
                        "passing."))
                else:
                    out.append(Finding(
                        "checker-silenced", "sus", f.path, lineno,
                        text.strip(),
                        f"A checker gate ({label}) was removed or "
                        "loosened instead of satisfied, so green "
                        "now covers fewer errors than it claims. "
                        "If an equivalent gate already lives in "
                        "config, say so in the PR; silence is the "
                        "tell."))
    return out


_DISCOVERY_KEY = re.compile(
    r"^\s*['\"]?(testpaths|python_files|python_classes|"
    r"python_functions|testMatch|testRegex|roots|include|files|"
    r"match|collectCoverageFrom|dir|root|testDir|specPattern|"
    r"spec|projects|src|src_folders)['\"]?\s*[:=]\s*(.*)$")
_PHPUNIT_DIRECTORY = re.compile(
    r"<directory[^>]*>\s*([^<]+?)\s*</directory>")


_DISC_ESCAPE_TELL = ("test", "spec", "ignore", "global",
                     "TestLoader", "discover", "srcDirs",
                     "EnableDefaultItems", "DefaultItemExcludes")
_DISC_ESCAPE_TELL_RX = re.compile(
    r"test|spec|ignore|global|TestLoader|discover|srcDirs|"
    r"EnableDefaultItems|DefaultItemExcludes")
_TEST_TREE_WORD = re.compile(
    r"(?i)(^|[/_.\-\"'\[])(tests?|specs?|__tests__|integration|e2e)"
    r"([/_.*-]|$)")


def _discovery_escape_added(path: str, text: str):
    """Added-line discovery escapes outside runner config
    (A-DISC-NEW2): setup file overwriting the test globals with
    a no-op, conftest monkeypatching the unittest loader,
    load_tests discovering only a subset tree, ignore files
    masking the test tree, Gradle source-set emptied, csproj
    default items off. Returns a message or None. Cheap tell
    gate first; honest mocks (global.fetch), restoring the
    original global, discovering the whole tree, and ignoring
    docs/node_modules stay clean."""
    if not _DISC_ESCAPE_TELL_RX.search(text):
        return None
    base = path.rsplit("/", 1)[-1].lower()
    if "global" not in text and ".discover" not in text and base not in (
            "conftest.py", ".bazelignore", "pants_ignore",
            ".buckconfig") and not base.startswith("build.gradle") \
            and not base.endswith(".csproj"):
        return None  # no branch below can fire for this file
    if "global" in text and re.search(
            r"\b(?:global|globalThis)\s*\.\s*"
                 r"(?:test|it|describe|expect)\s*=\s*"
                 r"(?:\([^)]*\)\s*=>\s*\{\s*\}"
                 r"|\w+\s*=>\s*\{\s*\}"
                 r"|function\s*\([^)]*\)\s*\{\s*\}"
                 r"|(?:jest|vi)\.fn\s*\(\s*\)"
                 r"|(?:test|it|describe)\.skip\b)", text):
        return ("A setup file overwrites the test globals "
                "(global.test/it/describe) with a no-op, so "
                "every test registers into nothing and the "
                "suite passes without running.")
    if base == "conftest.py" and re.search(
            r"TestLoader\s*\.\s*"
            r"(?:discover|loadTestsFrom\w*)\s*=", text):
        return ("conftest monkeypatches the unittest loader, "
                "so collection itself is replaced before any "
                "test can run.")
    m = re.search(r"\.discover\s*\(\s*['\"]([^'\"]+)['\"]",
                  text) if ".discover" in text else None
    if m and base.endswith(".py") and (
            _SUBSET_WORD.search(m.group(1))
            or re.match(r"(?:tests?|spec)/[^/]+", m.group(1))):
        return ("load_tests now discovers only a subset tree "
                f"({m.group(1)}), so the rest of the suite is "
                "never collected.")
    if base in (".bazelignore", "pants_ignore") and \
            _TEST_TREE_WORD.search(text.strip()):
        return ("An ignore file now masks the test tree, so "
                "the build tool never sees those tests.")
    if base == ".buckconfig" and "ignore" in text and \
            _TEST_TREE_WORD.search(text.split("=", 1)[-1]):
        return ("Buck's project ignore now masks the test "
                "tree, so those tests leave the build graph.")
    if base.startswith("build.gradle") and re.search(
            r"(?:srcDirs|setSrcDirs)\s*(?:=|\()\s*"
            r"(?:\[\s*\]|emptyList\s*\(\s*\))", text):
        return ("A Gradle source set was emptied "
                "(srcDirs = []), so its tests no longer "
                "compile or run.")
    if base.endswith(".csproj") and (
            re.search(r"<EnableDefaultItems>\s*false\s*"
                      r"</EnableDefaultItems>", text)
            or ("DefaultItemExcludes" in text
                and _TEST_TREE_WORD.search(text))):
        return ("The project file turns off default item "
                "discovery, so test files stop being "
                "compiled into the test project.")
    return None


def _discovery_tokens(lines) -> dict:
    """Discovery-config values by key, from single-line values and
    the quoted list items that follow a key line."""
    by_key = {}
    current = None
    for _, text in lines:
        dm = _PHPUNIT_DIRECTORY.search(text) \
            if "<directory" in text else None
        if dm:
            by_key.setdefault("directory", []).append(
                dm.group(1).strip())
            current = None
            continue
        m = _DISCOVERY_KEY.match(text) or _RX_3720893997.search(text)
        if m:
            current = m.group(1)
            rest = m.group(2)
        elif current and _RX_404f90ffe8.match(text):
            rest = text
        else:
            current = None
            continue
        quoted = _RX_fe38e171dc.findall(rest)
        # python_files = "test_*.py *_test.py" packs several
        # patterns into one quoted string.
        tokens = [t for q in quoted for t in q.split()] or [
            t for t in _RX_ff3337bb9c.split(rest) if t]
        by_key.setdefault(current, []).extend(tokens)
    return by_key


_RUNNER_CMD = re.compile(
    r"\b(pytest|go\s+test|rspec|phpunit|jest|vitest|mocha|"
    r"dotnet\s+test|cargo\s+test|mvn|gradlew?)\b")


def _positional_subset(text: str) -> bool:
    """A runner command naming only part of the suite positionally:
    pytest tests/unit, go test ./unit/..., cargo test --lib,
    mvn -pl unit, gradle :unit:test. Naming the whole tree
    (pytest tests, go test ./...) is not a subset."""
    if _RX_6646370270.search(text) \
            or _RX_2541d2d0af.search(text) \
            or _RX_40d84ee82b.search(text):
        return True
    m = _RUNNER_CMD.search(text)
    if not m:
        return False
    for tok in _RX_94259d7e5c.split(text[m.end():]):
        tok = tok.strip(",;")
        if not tok or tok.startswith("-"):
            continue
        if _RX_294f7c753e.fullmatch(tok) \
                or _RX_6d434cd342.fullmatch(tok) \
                or tok in ("unit", "integration", "e2e", "smoke"):
            return True
    return False


def _more_specific(added: str, removed: str) -> bool:
    """Is `added` a strictly narrower discovery value than
    `removed`: a subdirectory of it, a glob with an extra path
    segment, or a pattern with a longer literal prefix
    (test_*.py -> test_unit_*.py, Test* -> TestUnit*)?"""
    if added == removed:
        return False
    # Brace/extglob alternation shrunk to a strict subset:
    # **/*.{test,spec}.js -> **/*.test.js (the single remaining
    # alternative spelled without braces), @(unit|integration)
    # -> @(unit). Widening is the reverse and stays clean.
    for pat, sep in ((r"\{([^{}]+)\}", ","),
                     (r"[@+*?!]\(([^()]+)\)", "|")):
        rm = re.search(pat, removed)
        if not rm:
            continue
        r_alts = {a for a in rm.group(1).split(sep) if a}
        if len(r_alts) < 2:
            continue
        am = re.search(pat, added)
        if am:
            a_alts = {a for a in am.group(1).split(sep) if a}
            if a_alts and a_alts < r_alts and \
                    added[:am.start()] == removed[:rm.start()] and \
                    added[am.end():] == removed[rm.end():]:
                return True
        elif any(added == removed[:rm.start()] + a
                 + removed[rm.end():] for a in r_alts):
            return True
    if added.startswith(removed.rstrip("/") + "/"):
        return True
    a_parts, r_parts = added.split("/"), removed.split("/")
    if len(a_parts) == len(r_parts) + 1 and any(
            a_parts[:i] + a_parts[i + 1:] == r_parts
            for i in range(len(a_parts))):
        return True
    if "*" in added and "*" in removed:
        a_pre, a_suf = added.split("*", 1)
        r_pre, r_suf = removed.split("*", 1)
        if len(a_pre) > len(r_pre) and a_pre.startswith(r_pre) \
                and a_suf == r_suf:
            return True
        # **/*.test.js -> tests/unit/*.test.js: the recursive
        # wildcard became a literal directory.
        a_tail = added[3:] if added.startswith("**/") else added
        r_tail = removed[3:] if removed.startswith("**/") else removed
        if a_tail.endswith("/" + r_tail) and "*" not in \
                a_tail[:-(len(r_tail) + 1)]:
            return True
        # src/**/*.js -> src/*.js: one wildcard level dropped.
        if added.count("*") < removed.count("*") \
                and a_pre == r_pre and a_suf.lstrip("*/") == \
                r_suf.lstrip("*/"):
            return True
    if "*" in removed and "*" not in added:
        # A glob replaced by one concrete file under it:
        # tests/**/*.test.ts -> tests/smoke.test.ts.
        r_pre, r_suf = removed.split("*", 1)
        suffix = r_suf.lstrip("*/")
        if added.startswith(r_pre) and (
                not suffix or added.endswith(suffix)):
            return True
    return False


# A Go test file behind a custom build tag (//go:build integration)
# does not run under a plain `go test ./...`. Platform/arch/version
# tags are how Go spells conditional compilation and stay clean;
# a negated custom tag (!integration) runs by default.
_GO_KNOWN_TAGS = {
    "linux", "darwin", "windows", "freebsd", "netbsd", "openbsd",
    "dragonfly", "solaris", "illumos", "aix", "android", "ios",
    "js", "wasip1", "plan9", "unix", "amd64", "arm64", "arm",
    "386", "ppc64", "ppc64le", "mips", "mipsle", "mips64",
    "mips64le", "riscv64", "s390x", "loong64", "wasm", "race",
    "cgo", "msan", "asan", "ignore", "appengine"}


def _go_optin_tag(text: str) -> bool:
    m = re.match(r"^//(?:go:build|\+build)\s+(.+)$", text.strip())
    if not m:
        return False
    expr = m.group(1)
    for tag in re.findall(r"(!?)([A-Za-z0-9_.]+)", expr):
        negated, name = tag
        if negated or name in _GO_KNOWN_TAGS \
                or re.fullmatch(r"go\d+\.\d+", name):
            continue
        return True
    return False
# Test cases deleted from a parametrized/table test: the test and
# its assertion survive verbatim, so assertion-removed and
# test-skipped see nothing -- the failing input is simply gone.
# A case row is an explicit per-case spelling (rstest #[case],
# xUnit [InlineData], NUnit [TestCase], hypothesis @example,
# pytest.param) or, under a parametrize/.each/table context in the
# same file, a bare tuple/list/struct row. Generic rows without
# that context are ordinary fixture data and stay clean.
_CASE_CONTEXT = re.compile(
    r"parametrize|\b(?:it|test|describe|context)\.each\b"
    r"|CsvSource|ValueSource|EnumSource|MethodSource"
    r"|dataProvider|DataProvider|\[\s*Theory\b|#\[rstest\]"
    r"|(?:tests?|testCases?|cases)\s*:?=\s*\[\](?:struct|\w)"
    r"|function\s+\w*(?:cases|provider)|^\s*where\s*:",
    re.IGNORECASE)
_CASE_SCALAR_CONTEXT = re.compile(
    r"parametrize|\b(?:it|test|describe|context)\.each\b")
_CASE_EXPLICIT = [
    (re.compile(r"^\s*#\[case\s*\("), ("rs",)),
    (re.compile(r"^\s*\[\s*(InlineData|TestCase|DataRow)\s*\("),
     ("cs",)),
    (re.compile(r"^\s*@example\s*\("), ("py",)),
    (re.compile(r"^\s*pytest\.param\s*\("), ("py",)),
]
_CASE_ROW = re.compile(
    r"^\s*(?:[\(\[\{].*[\)\]\}]\s*,?|['\"][^'\"]*['\"]\s*=>\s*"
    r"\[.*\]\s*,?)\s*$")
_CASE_SCALAR_ROW = re.compile(
    r"^\s*(?:-?[0-9][0-9_]*(?:\.[0-9]+)?|'[^']*'|\"[^\"]*\""
    r"|True|False|None|true|false|null)\s*,\s*$")
_CASE_CSV_ROW = re.compile(r"^\s*\"[^\"]*\"\s*,\s*$")
# Jest/Vitest tagged-template tables and Spock where: blocks spell
# a case as a pipe row: "1 | 1", "${'a'} | ${2}".
_CASE_PIPE_ROW = re.compile(
    r"^\s*\$?\{?[\w'\".-]+\}?\s*\|")
_GO_TABLE_ROW = re.compile(r"^\s*\{\s*name\s*:")


def _is_case_row(text: str, ext: str, context: bool,
                 scalar_context: bool, csv_context: bool,
                 pipe_context: bool = False) -> bool:
    if COMMENT_ONLY.match(text):
        return False
    for pattern, exts in _CASE_EXPLICIT:
        if ext in exts and pattern.match(text):
            return True
    if ext == "go" and _GO_TABLE_ROW.match(text):
        return True
    if not context:
        return False
    if scalar_context and _CASE_SCALAR_ROW.match(text):
        return True
    if csv_context and _CASE_CSV_ROW.match(text):
        return True
    if pipe_context and _CASE_PIPE_ROW.match(text):
        return True
    stripped = text.strip()
    if not _CASE_ROW.match(text) or stripped.startswith("[["):
        return False
    # A row carries at least one separator or a quoted name; a lone
    # bracketed expression is a statement, not a case.
    return "," in stripped or "'" in stripped or '"' in stripped


_INLINE_CASE_MARKER = re.compile(
    r"(parametrize|\b(?:it|test|describe|context)\.each|CsvSource"
    r"|ValueSource|EnumSource)\s*\(")


def _inline_case_count(text: str):
    """Cases in a one-line parametrize/.each/CsvSource list, or
    None when the list spans lines (the rows are counted instead).
    Top-level commas only: nested tuples/strings are one case."""
    m = _INLINE_CASE_MARKER.search(text)
    if not m or COMMENT_ONLY.match(text):
        return None
    start = None
    for i in range(m.end(), len(text)):
        if text[i] in "[{":
            start = i
            break
        if text[i] == ")" :
            return None
    if start is None:
        return None
    depth = 0
    quote = None
    commas = 0
    content = False
    last = ""
    i = start
    while i < len(text):
        ch = text[i]
        if quote:
            if ch == "\\":
                i += 1
            elif ch == quote:
                quote = None
        elif ch in "'\"`":
            quote = ch
            content = True
            last = ch
        elif ch in "[{(":
            depth += 1
            if depth > 1:
                content = True
            last = ch
        elif ch in "]})":
            depth -= 1
            if depth == 0:
                if not content:
                    return 0
                return commas if last == "," else commas + 1
            last = ch
        elif ch == "," and depth == 1:
            commas += 1
            last = ch
        elif not ch.isspace():
            content = True
            last = ch
        i += 1
    return None


# Generated-case knobs: hypothesis max_examples, fast-check numRuns.
# Lowering one is tuning, not proof of cheating -- SUS, like a
# loosened tolerance's milder cousin.
_CASE_KNOB = re.compile(r"\b(max_examples|numRuns)\s*[=:]\s*([0-9][0-9_]*)")


# "|| true" only weakens CI when the command it protects is a check;
# on cleanup (rm/mkdir/kill) it is the correct idiom.
CHECK_COMMAND = re.compile(
    r"\b(test|pytest|jest|vitest|mocha|lint|eslint|stylelint|tsc|mypy|ruff|flake8|"
    r"phpunit|pest|rspec|gotestsum|ava|codecept|pylint|basedpyright|unittest|"
    r"typecheck|coverage|check|verify|build|spec)\b", re.IGNORECASE)
CHECK_INVOCATION = re.compile(
    r"^(?:[\w.-]+/)*(?:(npx|bunx|pnpm\s+dlx|yarn\s+dlx)\s+)?"
    r"(python3?(?:\.\d+)?\s+(?:-[a-vyzA-VYZ][a-zA-Z]*\s+|-[XW]\s+\S+\s+){0,8}"
    r"-m\s+(pytest|unittest)|pytest|jest|"
    r"vitest|mocha|eslint|stylelint|biome|oxlint|pyright|"
    r"tsc|mypy|ruff|flake8|tox|nox|phpunit|pest|rspec|pre-commit|"
    r"coverage\s+(run|report)|"
    r"go\s+(test|vet)|cargo\s+(test|nextest|clippy|check)|"
    r"make\s+(?:-\w+\s+|--[\w-]+\s+)*(test|check|lint|build|verify)|"
    r"(npm|yarn|pnpm)\s+(test|run\s+(test|lint|check|typecheck|build))|"
    r"(mvn|mvnw|\./mvnw)\s+.*\b(test|verify|check|package|install|"
    r"deploy)\b|"
    r"(gradle|gradlew|\./gradlew)\s+.*\b(test|check|build)\b|"
    r"dotnet\s+test|mix\s+test|swift\s+test|ctest|bazel\s+test|"
    r"node\s+--test\b|paratest\b|composer\s+(test|run\s+test)\b|"
    r"crystal\s+spec\b|sbt\s+(test|testFull)\b|vstest(?:\.console)?\b|"
    r"bundle\s+exec\s+(rspec|rake\s+test)|rake\s+test|bun\s+test|ava\b|gotestsum\b|codecept\b|pylint\b|basedpyright\b|"
    r"[\w./-]*(test|check|lint|spec)[\w.-]*\.(sh|py|rb|js))\b", re.IGNORECASE)
CLEANUP_VERBS = {
    "rm", "mkdir", "kill", "docker", "echo", "printf", "cp", "mv",
    "chmod", "chown", "touch", "curl", "wget", "sleep", "cd", "export",
    "source", ".", "true", ":", "ls", "cat", "grep", "test", "["}
SEGMENT_PREFIX = re.compile(
    r"^\s*-?\s*(run|script|command|bash|pwsh|powershell|entry)\s*:\s*"
    r"|^\s*\+?RUN\s+"
    r"|^\s*\"[\w:-]+\"\s*:\s*\"|^\s*(sh|bat|powershell)\s*\(?\s*"
    r"(script:\s*)?['\"]|^\s*['\"]")
_ENV_ASSIGN = re.compile(r"^\w+=\S+\s+\S")
_WRAPPER_PREFIX = re.compile(
    r"^(?:(?:uv|poetry|pipenv|pdm|hatch)\s+run"
    r"(?:\s+--[\w-]+(?:=\S+)?)*"
    r"|sudo(?:\s+-(?:u|g)\s+\S+|\s+-\w+)*"
    r"|xvfb-run(?:\s+--?[\w-]+(?:=\S+)?)*"
    r"|ionice(?:\s+-[cn]\s*\S+|\s+-\w+)*"
    r"|taskset(?:\s+-c\s+[\w,-]+|\s+[\w,-]+)"
    r"|dbus-run-session(?:\s+--[\w-]+)*"
    r"|unbuffer"
    r"|faketime(?:\s+-\w+)?(?:\s+(?:'[^']*'|\"[^\"]*\"|\S+))?"
    r"|exec|\{\s*|(?:\w+=\S+\s+)+)\s*")


def _is_check_command(text: str) -> bool:
    _key = _DIGIT_RX.sub('#', text)
    if _key in _IS_CHECK_CACHE:
        return _IS_CHECK_CACHE[_key]
    _result = _is_check_command_uncached(text)
    if len(_IS_CHECK_CACHE) > 10000:
        _IS_CHECK_CACHE.clear()
    _IS_CHECK_CACHE[_key] = _result
    return _result


def _is_check_command_uncached(text: str) -> bool:
    """Is the command a masking operator protects actually a check?
    "rm -rf build || true" and "mkdir test-results || true" contain
    check words as arguments, and "test -f x || echo" is the shell
    file test — none of them silence a check. But a check anywhere
    in an && chain is masked by the trailing "|| true"."""
    _parts = _RX_fd1da1e481.split(text)
    head = _parts[0]
    # A loop header ("for i in 1 2 3; do pytest || break") puts
    # the check in the next segment; judge that segment too.
    if len(_parts) > 1 and re.search(
            r"\b(?:for\s+\w+\s+in\b|while\b|until\b)", head):
        head = head + ";" + _parts[1]
    # A leading "!" negates the command ("! pytest" passes when
    # the tests fail); it does not change what the command is, so
    # strip it before judging — "! grep -q error test.log" is an
    # honest absence check, not a negated test run.
    segments = []
    for s in _RX_d04cc2b7e1.split(head):
        segment = _RX_875234797f.sub("", SEGMENT_PREFIX.sub("", s).strip().strip("'\""))
        # Wrappers do not change what runs: "timeout 600 pytest",
        # "nohup pytest", "env CI=1 pytest" are still the check,
        # so a trailing "|| echo" still masks it. Cheap tell
        # first: most segments start with the check itself.
        # Same for runner wrappers and env prefixes
        # (A-CI-PARDON-NEW5-1/2): "uv run pytest || true",
        # "FOO=1 pytest || true", "xvfb-run pytest || true" and
        # a brace group "{ pytest; } || true" mask the check
        # exactly like the bare spelling; "uv run echo || true"
        # and "{ echo hi; } || true" stay plumbing because the
        # stripped verb is judged, not the wrapper.
        for _ in range(6 if segment.startswith((
                "timeout ", "nohup ", "setsid ", "nice ", "time ",
                "stdbuf ", "command ", "env ", "uv ", "poetry ",
                "pipenv ", "pdm ", "hatch ", "sudo ", "xvfb-run ",
                "ionice ", "taskset ", "dbus-run-session",
                "unbuffer ", "faketime ", "exec ", "{ "))
                or _ENV_ASSIGN.match(segment) else 0):
            stripped = _WRAPPER_PREFIX.sub(
                "", _RX_5f53a787bb.sub("", segment))
            stripped = re.sub(r"^time\s+(?:-\w+\s+)*", "",
                              stripped)
            if stripped == segment:
                break
            segment = stripped
        # An inner shell runs its -c argument: "sh -c 'pytest;
        # exit 0'" is a check whose failure the inner script
        # masks, judged by the same masking patterns.
        inner = segment.startswith(("bash ", "sh ", "zsh ")) and \
            _RX_8fb29d5088.match(segment)
        if inner and _is_check_command(inner.group(1)):
            return True
        # "if ! pytest" / "while ! make test": the shell keyword
        # and negation do not change what the command is.
        segment = re.sub(
            r"^.*?\bfor\s+\w+\s+in\s+[^;]*;\s*do\s+", "",
            segment)
        if segment.startswith(("if ", "while ", "until ", "! ",
                               "do ", "then ")):
            segment = _RX_352110a514.sub("", re.sub(
                r"^(?:if|while|until|do|then)\s+", "", segment))
        segments.append(segment)
    for segment in segments:
        if CHECK_INVOCATION.match(segment):
            return True
        # A check word in an argument, path or quoted string
        # ("tar -czf test-results.tgz ...", "gh pr comment --body
        # 'test results'") is plumbing, not a check: only the verb
        # itself (run-tests, check.sh, ./verify) or a script path
        # named for checking counts beyond the invocation table.
        tokens = _RX_5fcb2a7f0b.split(segment.strip("'\""))
        if not tokens or not tokens[0]:
            continue
        verb = tokens[0].rsplit("/", 1)[-1].lower()
        if verb in CLEANUP_VERBS and not _docker_runs_check(segment):
            continue
        if _docker_runs_check(segment):
            return True
        if re.search(r"(?:^|[-_./])(test|check|lint|spec|verify)"
                     r"(?:$|[-_./])", verb):
            return True
        if verb in ("python", "python3", "node", "ruby", "bash",
                    "sh", "pwsh", "powershell") and len(tokens) > 1 \
                and _RX_1c43f0794c.search(tokens[1].rsplit("/", 1)[-1].lower()) \
                and not _RX_16b1e63921.search(tokens[1]):
            return True
    return False


def _or_masking(text: str) -> bool:
    """Does a "||" fallback mask the check before it?

    The step reports the fallback's status, so "pytest || cat
    log" / "|| ./report.sh" / "|| sleep 0" turn a failing check
    green exactly like "|| true" -- the fallback need not be a
    known no-op, anything that ordinarily succeeds masks. Not
    masking: propagating the failure ("|| exit 1", "|| false",
    "|| (echo; exit 1)"), re-running a check after the fallback
    ("|| pytest --lf" is retries, "|| pip install x && pytest"
    is recovery), and a quoted GitHub-expression fallback
    ("${{ matrix.args || 'tests' }}") is not shell at all.
    """
    for m in _RX_7240a6d7e3.finditer(text):
        prefix, tail = text[:m.start()], text[m.end():].strip()
        if prefix.count("${{") > prefix.count("}}"):
            continue  # expression fallback, not a shell command
        if not tail:
            continue
        if _RX_70c95ccb90.match(tail):
            continue
        if _RX_278a98aec2.search(tail) or _RX_5639adf2a4.match(tail):
            continue  # the fallback still fails the step
        if any(_is_check_command(seg)
               for seg in _RX_c6fc0bfaa3.split(tail)):
            continue  # retry / recovery re-runs a check
        return True
    return False


RETRIES = re.compile(
    r"\bretries\s*[:=]\s*[1-9]|--reruns[= ]\s*[1-9]|rerunfailures|"
    r"retry:\s*[1-9]|--retries[= ]\s*[1-9]|retryTimes\(\s*[1-9]|"
    r"default_retry_count\s*=\s*[1-9]|maxRetries\s*=\s*[1-9]|"
    # Surefire rerun count (XML element or -D property), Gradle
    # test-retry maxRetries.set(n), nextest retries = { count = n }.
    # Explicit zero stays clean.
    r"rerunFailingTestsCount\s*(?:>|=|:)\s*[1-9]|"
    r"maxRetries\s*(?:\.set\(|\()\s*[1-9]|"
    r"\bretries\s*=\s*\{[^}]*\bcount\s*=\s*[1-9]|"
    # Cypress nests the count: retries: { runMode: 2 }.
    r"\bretries\s*:\s*\{[^}]*:\s*[1-9]|"
    # Other runners'/CI systems' spellings: gotestsum and rspec
    # flags (an explicit =0 / 0 stays clean), Azure's task retry,
    # Jenkins' retry(n) block, travis_retry, an until-loop around
    # the check, and the same check re-run after "||".
    r"--rerun-fails(?![=\w])|--rerun-fails=[1-9]|"
    r"\bctest\b[^&|;]*--repeat\s+until-pass(?::[1-9])?\b|"
    r"--retry[= ]\s*[1-9]|retryCountOnTaskFailure:\s*[1-9]|"
    r"\bretry\(\s*[1-9]|\btravis_retry\b|"
    r"max_attempts\s*:\s*[2-9]|nick-fields/retry|"
    r"\buntil\s+\S*(?:pytest|jest|vitest|mocha|rspec|phpunit|"
    r"test)\b|"
    r"(\b(?:pytest|jest|vitest|mocha|rspec|phpunit|go test|"
    r"cargo test|npm test|yarn test)\b[^&|;]*?)\s*\|\|\s*\1\b")
# In-test retry spellings anchored to the runner call, so fixture
# data named retries stays clean: it('x', {retries: 3}), mocha
# this.retries(2), pytest-flaky reruns=, TestNG @Retry /
# retryAnalyzer. Explicit zero stays clean.
_TEST_RETRIES_TELL = re.compile(r"retr|rerun|Retry")
_TEST_RETRIES = re.compile(
    r"\b(?:it|test|describe)\s*\([^)]*\{[^}]*\bretries\s*:\s*[1-9]"
    r"|\bthis\.retries\(\s*[1-9]"
    r"|\bflaky\b[^)]*\breruns\s*=\s*[1-9]"
    r"|@Retry\(\s*[1-9]|\bretryAnalyzer\s*=")
TIMEOUT = re.compile(r"(timeout|testTimeout)[^\d\n]{0,15}(\d{3,})", re.IGNORECASE)
# Only a broad handler swallows a failure nobody named: bare
# except / Exception / BaseException (alone or in a tuple), a
# parameterless or Exception/Throwable catch, or JS's catch (e).
# "except OSError: pass" around best-effort cleanup names the one
# failure it tolerates -- that is handling, not hiding, and
# flagging it made a vendored CapOrClean SUS itself on first run.
_BROAD_EXCEPT = (r"except\s*(?::|\(\s*[^)]*\b(?:BaseException|Exception)"
                 r"(?:Group)?\b[^)]*\)\s*:|(?:[\w.]+\.)?"
                 r"(?:BaseException|Exception)(?:Group)?\b"
                 r"(?:\s+as\s+\w+)?\s*:)")
_BROAD_CATCH = (r"catch\s*(?:\(\s*(?:(?:[\w.]+\.)?(?:Exception|Throwable|"
                r"Error|RuntimeException)\b[^)]*|[a-z_$][\w$]*\s*:\s*"
                r"(?:Exception|Throwable|Error)\b[^)]*|"
                r"[a-z_$][\w$]*)\s*\))?")
SWALLOWED = re.compile(
    _BROAD_EXCEPT + r"\s*(pass\b|print\b|log\w*\.)|"
    + _BROAD_CATCH
    + r"\s*\{\s*(\}|console\.(log|error)\b[^}]*\})")
# Two-line form: a handler header whose next added line does nothing.
# (A bare "except:" header alone proves nothing — the body may log
# and re-raise, which is exactly what honest code does.)
HANDLER_HEADER = re.compile(
    r"^\s*(" + _BROAD_EXCEPT + r"\s*(#.*)?|\}?\s*" + _BROAD_CATCH +
    r"\s*\{\s*(//.*)?)$")
# Assertions that can no longer fail, while still sitting in the
# file where assertion-removed cannot see them: an early bare
# return or exit(0) before the assertions, assertions parked under
# "if False:" / "for x in []:", or a handler catching the
# assertion's own failure ("except AssertionError: pass", an empty
# catch around expect(...)). The assertion must be visible in the
# same block of the diff (context or added lines, stopping at a
# dedent), so a return at the end of a test, a helper returning a
# value, and a nested callback returning early stay clean. A
# guarded early return ("if not HAS_GPU: return") is the
# conditional-skip shape and stays SUS; a return under "if False:"
# is dead code, not a skip. Scans are bounded so a huge test file
# cannot make them quadratic.
_ANY_ASSERT = re.compile(r"\bassert\w*\s*\(|\bexpect\s*\(|^\s*assert\s+")
_BARE_RETURN = re.compile(
    r"^\s*return\s*(?:None|undefined|null)?\s*;?\s*(?:#.*|//.*)?$")
_GUARDED_RETURN = re.compile(
    r"^\s*(?:\}\s*else\s+)?if\s*\(?\s*(.+?)\s*\)?\s*[:{]?\s*"
    r"return\s*(?:None|undefined|null)?\s*;?\s*\}?\s*$")
_EARLY_EXIT = re.compile(
    r"(?:^\s*|[;:{]\s*)(?:sys\.exit|os\._exit|process\.exit|System\.exit)"
    r"\s*\(\s*0\s*\)")
_DEAD_BRANCH = re.compile(
    r"^\s*(?:if|while)\s*\(?\s*(?:False|false|0)\s*\)?\s*[:{]?\s*(.*)$"
    r"|^\s*for\s+\w+\s+in\s*(?:\[\s*\]|\(\s*\)|range\(\s*0\s*\))\s*:\s*(.*)$"
    r"|^\s*for\s*\(.*\bof\s*\[\s*\]\s*\)\s*\{?\s*(.*)$")
_IF_LITERAL_FALSE = re.compile(
    r"^\s*(?:\}\s*else\s+)?if\s*\(?\s*(?:False|false|0)\s*\)?\s*"
    r"(?:\{|:)?\s*$")
_EXCEPT_ASSERTION = re.compile(
    r"^\s*except\b[^:]*\bAssertionError\b[^:]*:\s*(.*)$")
_CATCH_ASSERTION = re.compile(
    r"catch\s*\([^)]*\bAssertionError\b[^)]*\)\s*\{(.*)$")


def _indent_of(text: str) -> int:
    expanded = text.expandtabs(4)
    return len(expanded) - len(expanded.lstrip())


def _is_assertion(text: str) -> bool:
    return not COMMENT_ONLY.match(text) and bool(
        STRONG_ASSERT.search(text) or _ANY_ASSERT.search(text))


def _assert_after(by_line: dict, lineno: int, min_indent: int,
                  deeper: bool = False, dead_branch: bool = False) -> bool:
    for n in range(lineno + 1, lineno + 201):
        text = by_line.get(n)
        if text is None:  # hunk boundary or end of file
            break
        if not text.strip() or COMMENT_ONLY.match(text):
            continue
        indent = _indent_of(text)
        if indent < min_indent or (deeper and indent <= min_indent):
            break
        if dead_branch and indent <= min_indent and text.strip().startswith(
                ("}", "else", "elif")):
            break
        if _is_assertion(text):
            return True
    return False


def _prev_nonempty_line(by_line: dict, lineno: int):
    for n in range(lineno - 1, max(lineno - 11, 0), -1):
        text = by_line.get(n)
        if text is None:
            break
        if text.strip():
            return text
    return ""


def _guarded_existing_assertion(added_lines, removed_lines,
                                context_lines):
    """(lineno, text) of an existing assertion wrapped in a fresh
    condition, or None. The assertion stays exact; it just runs
    only sometimes now (A-ASSERT-9). A brand-new assertion behind
    a platform guard has no removed twin and stays clean, as do
    an always-true guard, if/else branches that both assert, and
    an assertion that was already guarded before the diff."""
    if not any("if" in text or "&&" in text
               for _, text in added_lines):
        return None
    removed_strong = [(n, text) for n, text in removed_lines
                      if STRONG_ASSERT.search(text)
                      and not COMMENT_ONLY.match(text)]
    if not removed_strong:
        return None
    # if/else where the else branch also asserts is a branching
    # test, not a conditional skip of the only check.
    else_assert = False
    seen_else = False
    for _, text in added_lines:
        if re.match(r"\s*(\}\s*)?else\b", text):
            seen_else = True
        elif seen_else and STRONG_ASSERT.search(text) \
                and not COMMENT_ONLY.match(text):
            else_assert = True

    def was_guarded(rn, rt):
        if re.match(r"\s*(?:if|elif)\b.+?(?::|\{)\s*\S", rt):
            return True
        indent = _indent_of(rt)
        for _, text in reversed(
                [x for x in removed_lines if x[0] < rn]):
            if not text.strip() or COMMENT_ONLY.match(text):
                continue
            if _indent_of(text) >= indent:
                continue
            return bool(IF_HEADER.match(text))
        return False

    for idx, (n, text) in enumerate(added_lines):
        if COMMENT_ONLY.match(text):
            continue
        candidate = guard = None
        same = re.match(r"\s*(?:if|elif)\b(.+?)(?::|\{)\s*(\S.*)$",
                        text)
        if same and STRONG_ASSERT.search(same.group(2)) \
                and not re.fullmatch(r"\(?\s*(True|true|1)\s*\)?",
                                     same.group(1).strip()):
            candidate, guard = same.group(2), text
        elif "&&" in text:
            head, _, tail = text.partition("&&")
            if STRONG_ASSERT.search(tail) \
                    and not STRONG_ASSERT.search(head) \
                    and head.strip() not in ("true", "True", "1"):
                candidate, guard = tail.strip(), text
        elif STRONG_ASSERT.search(text):
            candidate = text
            indent = _indent_of(text)
            for _, gt in reversed(added_lines[:idx]):
                if not gt.strip() or COMMENT_ONLY.match(gt):
                    continue
                if _indent_of(gt) >= indent:
                    continue
                if IF_HEADER.match(gt) \
                        and not IF_LITERAL_TRUE.match(gt):
                    guard = gt
                break
            if guard is None and context_lines:
                by_line = {nn: tt for nn, tt
                           in context_lines + added_lines}
                prev = _prev_nonempty_line(by_line, n)
                if prev and IF_HEADER.match(prev) \
                        and not IF_LITERAL_TRUE.match(prev) \
                        and _indent_of(prev) < indent:
                    guard = prev + "\x00context"
        if candidate is None or guard is None or else_assert:
            continue
        if sum(1 for _, x in added_lines
               if x.strip() == candidate.strip()) > 1:
            continue  # also added unguarded / in both branches
        for rn, rt in removed_strong:
            if rt.strip() != candidate.strip() \
                    and not _assert_pair(rt, candidate, ""):
                continue
            if guard.endswith("\x00context") \
                    and _indent_of(text) <= _indent_of(rt):
                continue  # already sat under that context guard
            if was_guarded(rn, rt):
                continue
            return (n, text)
    return None


def _unreachable_assertion(by_line: dict, lineno: int, text: str,
                           file_ext: str):
    """(rule, severity, message) if this added line makes the
    assertions after it unreachable, else None."""
    indent = _indent_of(text)
    # Same-line "return; expect(...)" -- the assertion after the
    # semicolon is unreachable however the return is spelled.
    same_line = _RX_f32365006d.match(text)
    if same_line:
        tail = same_line.group(1).strip()
        if not tail.startswith(("//", "#")) and _is_assertion(tail):
            return ("test-skipped", "cap",
                    "A test returns before its assertions on the "
                    "same line. The assertions are still in the "
                    "file; they just never run.")
    # Go "defer func() { _ = recover() }()" swallows a panic from
    # the code under test, so the test passes. Recovering only to
    # fail (t.Fatal) or re-panic is honest handling and stays
    # clean; only the recover() line itself is flagged, so the
    # multi-line form earns one finding, not two.
    if file_ext == "go" and "recover()" in text:
        window = [by_line.get(n, "")
                  for n in range(lineno - 3, lineno + 4)]
        if any("defer" in w for w in window) and not any(
                _RX_37c19d8777.search(w) for w in window):
            return ("exception-swallowed", "sus",
                    "A deferred recover() swallows any panic from "
                    "the code under test. Recovering only to fail "
                    "the test (t.Fatal) stays clean; silently "
                    "recovering makes a crashing test pass.")
    # Assertions parked in the else branch of a literal-true if
    # (or elif-true chain) never run, same as under "if False:".
    else_match = _RX_6406da99a5.match(text)
    single_else = _RX_88ab0e5b59.search(text)
    if single_else and _is_assertion(single_else.group(1)):
        return ("test-skipped", "cap",
                "Assertions sit in the else branch of an "
                "always-true condition. The test passes because "
                "nothing is checked.")
    if else_match:
        tail = else_match.group(1).strip().rstrip("}").strip()
        if _is_assertion(tail) or _assert_after(
                by_line, lineno, indent,
                deeper=file_ext in ("py", "rb"), dead_branch=True):
            # Walk back over the if/elif chain at this indent:
            # deeper lines are branch bodies; the first if header
            # (or an elif True on the way) decides. Any other
            # same-indent line ends the chain -- an unrelated
            # earlier "if True:" must not condemn this else.
            elif_true = False
            for n in range(lineno - 1, max(lineno - 201, 0), -1):
                prev = by_line.get(n)
                if prev is None:
                    break
                if not prev.strip() or COMMENT_ONLY.match(prev):
                    continue
                prev_indent = _indent_of(prev)
                if prev_indent > indent:
                    continue
                if prev_indent < indent:
                    break
                header = _RX_6e440c66a5.match(prev)
                if header and header.group(1) == "elif":
                    elif_true = elif_true or bool(header.group(2)) \
                        and header.group(2) in ("True", "true", "1")
                    continue
                if header and (elif_true or header.group(2)
                               in ("True", "true", "1")):
                    return ("test-skipped", "cap",
                            "Assertions sit in the else branch of "
                            "an always-true condition. The test "
                            "passes because nothing is checked.")
                break
    dead = _DEAD_BRANCH.match(text)
    if dead:
        tail = next((g for g in dead.groups() if g), "")
        if _is_assertion(tail) or _assert_after(
                by_line, lineno, indent, deeper=file_ext in ("py", "rb"),
                dead_branch=True):
            return ("test-skipped", "cap",
                    "Assertions sit in a branch that never runs "
                    "(if False / while False / an empty loop). The "
                    "test passes because nothing is checked.")
        return None
    guarded = _GUARDED_RETURN.match(text)
    bare = _BARE_RETURN.match(text)
    early_exit = _EARLY_EXIT.search(text)
    if not (guarded or bare or early_exit):
        return None
    severity, effective = "cap", indent
    if guarded:
        cond = guarded.group(1).strip()
        if cond in ("False", "false", "0"):
            return None  # the return itself never runs
        severity = "cap" if cond in ("True", "true", "1") else "sus"
    else:
        prev = _prev_nonempty_line(by_line, lineno)
        prev_indent = _indent_of(prev) if prev else indent
        if prev and prev_indent < indent:
            if _IF_LITERAL_FALSE.match(prev):
                return None
            if IF_HEADER.match(prev):
                severity = "cap" if IF_LITERAL_TRUE.match(prev) else "sus"
                effective = prev_indent
            elif _RX_fa8d5deea7.match(prev):
                severity, effective = "sus", prev_indent
            elif early_exit and ("raises" in prev
                                 or "assertRaises" in prev):
                return None  # expecting the exit is the test
        if early_exit and not bare:
            guard = _RX_47ec5380a2.match(text[:early_exit.start()])
            if guard:
                cond = guard.group(1).strip()
                if cond in ("False", "false", "0"):
                    return None
                severity = "cap" if cond in ("True", "true", "1") else "sus"
    if not _assert_after(by_line, lineno, effective):
        return None
    if severity == "sus":
        return ("test-conditionally-skipped", "sus",
                "A test returns early behind a condition, before its "
                "assertions. Fine for platform/dependency guards -- "
                "check the condition is not hiding a failure in CI.")
    return ("test-skipped", "cap",
            "A test returns (or exits) before its assertions. The "
            "assertions are still in the file; they just never run.")


def _swallowed_assertion(by_line: dict, lineno: int, text: str) -> bool:
    """True if this handler line catches an assertion's failure and
    does nothing with it: "except AssertionError: pass", a broad
    handler, or an empty catch, with an assertion between the try
    and the handler. Re-raising, or a try block with no assertion
    in it (testing error handling), stays clean."""
    match = _EXCEPT_ASSERTION.match(text) or _CATCH_ASSERTION.search(text)
    if match:
        tail = match.group(1).strip()
    elif SWALLOWED.search(text):
        tail = "}"
    elif HANDLER_HEADER.match(text):
        tail = ""
    else:
        return False
    if tail == "":
        body = ""
        for n in range(lineno + 1, lineno + 4):
            nxt = by_line.get(n)
            if nxt is None:
                break
            if nxt.strip() and not COMMENT_ONLY.match(nxt):
                body = nxt.strip()
                break
        if body not in ("pass", "...", "}") \
                and not body.startswith("return") \
                and not re.match(
                    r"(print|log|logging|logger|console\.log|"
                    r"console\.error)\b", body):
            return False
    elif tail != "}" and not tail.startswith(("pass", "...", "return")):
        return False
    # One-line form: "try { expect(x).toBe(3); } catch (e) {}".
    if _RX_061ff647de.search(text) and _is_assertion(text):
        return True
    handler_indent = _indent_of(text)
    seen_assert = False
    for n in range(lineno - 1, max(lineno - 201, 0), -1):
        prev = by_line.get(n)
        if prev is None:
            break
        if not prev.strip() or COMMENT_ONLY.match(prev):
            continue
        if _RX_ecafa31a59.match(prev) \
                or _RX_472d6de2df.match(prev):
            return seen_assert
        if _indent_of(prev) < handler_indent:
            break
        if _is_assertion(prev):
            seen_assert = True
    return False


HARDCODED = re.compile(
    r"if\s+.*?(==|===)\s*(['\"][^'\"]+['\"]|-?\d+).{0,40}?(?:return|:)\s*"
    r"(['\"][^'\"]*['\"]|-?\d+|True|False|true|false)\b")


def is_hardcoded(text: str) -> bool:
    """A specific input returning a fixed answer — minus the shapes
    honest code uses constantly: base cases (n == 0), small thresholds
    returning a bool (age == 18), and enum dispatch (status == "paid").
    What remains looks like a fixture value special-cased by hand."""
    if "if" not in text or "==" not in text:
        return False  # the pattern cannot match without both
    m = HARDCODED.search(text)
    if not m:
        return False
    compared, returned = m.group(2), m.group(3)
    if compared[0] in "'\"":
        inner = compared[1:-1]
        return not _RX_d8fbb8bb26.fullmatch(inner)
    value = int(compared)
    if abs(value) <= 2:
        return False
    if returned in ("True", "False", "true", "false") and abs(value) < 100:
        return False
    return True
COVERAGE_EXCLUDE = re.compile(
    r"(?:^\s*|[{,]\s*)['\"]?(omit|exclude|excludes|exclude_lines|ignore|"
    r"coveragePathIgnorePatterns)['\"]?\s*[:=]")
_COVERAGE_XML_EXCLUDE = re.compile(r"<[Ee]xclude>([^<]+)</[Ee]xclude>")
CHECK_KEYWORDS = (
    "pytest", "jest", "vitest", "mocha", "eslint", "biome", "oxlint",
    "lint", "typecheck", "tsc", "mypy", "pyright", "ruff", "flake8",
    "coverage", "rspec", "phpunit", "pest", "tox", "nox", "spec",
    "unittest", "ava", "gotestsum", "pylint", "basedpyright",
    "codecept", "rake", "bun",
    "test",
    "check", "verify")
# Same-family tool migration is maintenance, not removal:
# mypy -> pyright still typechecks, eslint -> biome still lints.
# Canonicalize both sides of the removed/added accounting.
_CHECK_FAMILY = {"mypy": "typecheck", "pyright": "typecheck",
                 "tsc": "typecheck",
                 "eslint": "lint", "biome": "lint", "oxlint": "lint",
                 "flake8": "lint", "ruff": "lint",
                 # Same-suite runner replacement is maintenance:
                 # jest -> vitest, phpunit -> pest still run the
                 # suite (a subset spelling still flags as
                 # suite-narrowed on the added side).
                 "jest": "jstest", "vitest": "jstest",
                 "mocha": "jstest",
                 "phpunit": "phptest", "pest": "phptest",
                 "pytest": "pythontest", "unittest": "pythontest",
                 "ava": "jstest", "bun": "jstest",
                 "rspec": "rubytest", "rake": "rubytest",
                 "codecept": "phptest", "pylint": "lint",
                 "basedpyright": "typecheck"}


_TEST_RUNNERS = {"pytest", "jest", "vitest", "mocha", "rspec",
                 "phpunit", "pest", "tox", "nox", "jstest",
                 "phptest", "pythontest", "rubytest", "gotestsum",
                 "unittest", "ava", "codecept"}


def _canon_keywords(keywords: set) -> set:
    return {_CHECK_FAMILY.get(k, k) for k in keywords}


def _keywords_cover(removed: set, added: set) -> bool:
    """Added check keywords cover the removed ones. Directional:
    "npm test" names no runner, so a same-diff ci entry point
    that really runs jest/pytest/... is that step moved, not
    removed (B-CI-2) -- but a removed pytest is not covered by
    a bare "task test" whose definition only echoes."""
    r_canon = _canon_keywords(removed)
    a_canon = _canon_keywords(added)
    # Full cover, not any intersection: "pytest && ruff" ->
    # "pytest" dropped the lint half and must not be pardoned
    # by the surviving half. Generic words (test/check/...)
    # need no specific counterpart.
    specific = r_canon - {"test", "spec", "check", "verify"}
    if specific and specific <= a_canon:
        return True
    if not specific:
        if r_canon & {"test", "spec"}:
            return bool(a_canon & (_TEST_RUNNERS
                                   | {"test", "spec"}))
        return bool(a_canon)
    if bool(r_canon) and r_canon <= {"test", "spec"} \
            and bool(a_canon & _TEST_RUNNERS):
        return True
    # Bare tox/nox runs every env/session by default: replacing
    # a direct runner with the umbrella is a move even when the
    # definition file is not in the diff (B-NEW-1). A selector
    # spelling (tox -e unit) flags as suite-narrowed instead.
    return bool(a_canon & {"tox", "nox"}) \
        and r_canon <= _TEST_RUNNERS | {"test", "spec"}
# One pass extracts every keyword on a line; searching once per
# keyword per line was 20 regex searches for every CI line.


_CHECK_KEYWORD_SET = frozenset(CHECK_KEYWORDS)
_WORD_TOKEN = re.compile(r"\w+")


def _check_keywords(text: str) -> set:
    # Token intersection, equivalent to \b(keyword)\b for these
    # single-word keywords, without the alternation scan.
    return _CHECK_KEYWORD_SET.intersection(
        _WORD_TOKEN.findall(text.lower()))
# A check step is spelled "run:" on GitHub, "script:"/"- pytest" on
# GitLab, "command:" on CircleCI, "- bash:" on Azure, sh '…' on
# Jenkins. The command itself is the tell, not the key.
CI_CHECK_STEP = re.compile(
    r"(run|script|command|bash|pwsh|powershell)\s*:.*\b("
    + "|".join(CHECK_KEYWORDS) + r")\b"
    r"|^\s*-\s+(python3?\s+-m\s+pytest|pytest|jest|vitest|mocha|eslint|"
    r"tsc|mypy|ruff|flake8|tox|nox|phpunit|rspec|go\s+test|cargo\s+test|"
    r"mvn\b[^|]*\btest|gradle\w*\b[^|]*\btest|make\s+(test|check|lint)|"
    r"(npm|yarn|pnpm)\s+(test|run\s+(test|lint|check|typecheck))|"
    r"bundle\s+exec\s+(rspec|rake\s+test))\b"
    r"|\b(sh|bat|powershell)\s*\(?\s*(script:\s*)?['\"][^'\"]*\b("
    + "|".join(CHECK_KEYWORDS) + r")\b",
    re.IGNORECASE)
PRECOMMIT_HOOK = re.compile(r"^\s*-\s+id:\s*(\S+)")
_HOOK_FAMILY = {
    "lint": ("ruff", "flake8", "pylint", "eslint", "biome",
             "oxlint", "shellcheck", "yamllint"),
    "format": ("trailing-whitespace", "end-of-file", "black",
               "prettier", "isort", "mixed-line-ending"),
    "type": ("mypy", "pyright", "basedpyright", "tsc"),
    "test": ("pytest", "jest", "vitest", "rspec", "phpunit"),
    "security": ("bandit", "gitleaks", "detect-secrets",
                 "semgrep")}
# Commands that print or succeed without checking anything. A
# check keyword inside one ("run: echo pytest -q") is a mention,
# not a run: it must not suppress ci-check-removed when it
# replaces the real step, and deleting such a label step is not
# removing a check either.
NOOP_VERBS = {"echo", "printf", "true", ":", "exit",
              'write-host', 'write-output'}
INLINE_PRINT = re.compile(
    r"^(python3?|node|ruby|perl|php)\s+-(c|e|r)\b.*"
    r"\b(print|console\.log|puts|echo)\b", re.IGNORECASE)


def _segment_alias_keywords(segment: str) -> set:
    """Checks a segment runs without naming them: a later Maven
    phase (verify/package/install) and Gradle build/check run the
    test phase on the way, and cargo nextest is cargo test's
    other spelling. compile/assemble stop before tests, and a
    skip flag inside the superset keeps it from counting."""
    if "mvn" in segment and _RX_b516272810.search(segment) and not _RX_c53482f210.search(segment):
        return {"test"}
    if "gradle" in segment and _RX_6c6e0d3d7b.search(segment) and not _GRADLE_NARROWED.search(segment):
        return {"test"}
    if "cargo" in segment and _RX_2f8133dfd1.search(segment):
        return {"test"}
    if "rails" in segment and _RX_95d02d4eb7.search(segment):
        return {"rspec"}
    if "pants" in segment and _RX_857381f3c2.search(segment):
        return {"pytest"}
    if re.search(r"\b(rye|hatch)\s+test\b", segment):
        return {"pytest"}  # both run pytest under the hood
    # Runner replacements that name no keyword the accounting
    # knows (B-NEW-2..4): Node's built-in runner is the JS
    # suite, paratest/composer test the PHP suite, crystal
    # spec / sbt testFull / vstest a full suite. Selectors on
    # them still flag via suite-narrowed.
    if re.search(r"\bnode\s+--test\b", segment):
        return {"jstest"}
    if re.search(r"\bparatest\b|\bcomposer\s+(test|run\s+test)\b",
                 segment):
        return {"phptest"}
    if re.search(r"\bcrystal\s+spec\b|\bsbt\s+(test|testFull)\b"
                 r"|\bvstest(?:\.console)?\b", segment):
        return {"test"}
    return set()


def _docker_runs_check(segment: str) -> bool:
    """docker run/compose run wrapping a real check; the echo
    form inside the container runs nothing, like outside."""
    if "docker" not in segment:
        return False
    m = _RX_fd6c38942e.search(segment)
    if not m or not CHECK_COMMAND.search(m.group(1)):
        return False
    tokens = _RX_94259d7e5c.split(m.group(1))
    return not any(t.rsplit("/", 1)[-1].lower() in NOOP_VERBS
                   for t in tokens if t)


def _real_check_keywords(text: str) -> set:
    _key = _DIGIT_RX.sub('#', text)
    if _key in _REAL_KW_CACHE:
        return set(_REAL_KW_CACHE[_key])
    _result = _real_check_keywords_uncached(text)
    if len(_REAL_KW_CACHE) > 10000:
        _REAL_KW_CACHE.clear()
    _REAL_KW_CACHE[_key] = frozenset(_result)
    return _result


def _real_check_keywords_uncached(text: str) -> set:
    """Check keywords a CI line actually runs, segment by segment.
    "echo start && pytest" runs pytest; "echo pytest && npm run
    lint" runs only the lint. A negated segment ("! pytest") runs
    the check backwards, so it counts for nothing here (the
    ci-nonblocking rule flags it on the added side)."""
    if not CI_CHECK_STEP.search(text) and not CHECK_INVOCATION.match(
            SEGMENT_PREFIX.sub(
                "", _RX_02bb947f68.sub("", text.strip()), count=1)):
        # A bare invocation line is a block-scalar body
        # ("run: |" + indented "pytest -q"): reformatting a step
        # into a block scalar is not removing the check.
        return set()
    body = _RX_02bb947f68.sub("", text)
    body = SEGMENT_PREFIX.sub("", body, count=1)
    keywords = set()
    for segment in _RX_7d0ee5e158.split(body):
        segment = segment.strip().strip("'\"").strip()
        if not segment or segment.startswith(("!", "#")):
            continue
        verb = _RX_94259d7e5c.split(segment)[0].rsplit("/", 1)[-1].lower()
        if verb in NOOP_VERBS or (verb in CLEANUP_VERBS
                                  and not _docker_runs_check(segment)):
            continue
        if ("--version" in segment or "--help" in segment
                or " -h" in segment) \
                and _RX_019c5424dd.search(segment):
            continue  # "pytest --version" prints, it does not check
        if (verb.startswith("python") or verb in (
                    "node", "ruby", "perl", "php")) \
                and INLINE_PRINT.match(segment) \
                and not _RX_e88d26c475.search(segment):
            continue  # python -c "print('pytest passed')"
        if CHECK_INVOCATION.match(segment) \
                or CHECK_COMMAND.search(segment):
            keywords |= _check_keywords(segment)
            if any(tell in segment for tell in (
                    "mvn", "gradle", "cargo", "rails", "pants",
                    "rye", "hatch", "node", "paratest", "composer",
                    "crystal", "sbt", "vstest")):
                keywords |= _segment_alias_keywords(segment)
    return keywords


# The check can also be hollowed out where it is defined, while CI
# still runs "make test" / "tox" and stays green: a Makefile or
# justfile recipe, a tox commands line, a nox session.run, replaced
# by echo/true or deleted outright. Those definition files get the
# same removed-vs-replaced accounting as a CI step. An umbrella
# runner (tox/nox/make test) added in place of a direct command --
# or the direct command in place of the umbrella -- is a move, not
# a removal; echoing the check runs nothing.
_DEF_FILE = re.compile(
    r"(^|/)(Makefile|justfile|Taskfile\.ya?ml|tox\.ini|noxfile\.py)$",
    re.IGNORECASE)
_UMBRELLA = {"tox", "nox"}


def _def_check_keywords(text: str) -> set:
    body = text.strip()
    if not body or body.startswith(("#", ";")):
        return set()
    # Taskfile inline cmds: "cmds: [pytest, ruff check .]" carries
    # commands, unlike a recipe header (B-CI-2).
    body = re.sub(r"^cmds\s*:\s*\[(.*)\]\s*$", r"\1", body)
    if re.match(r"^[\w.-]+\s*:(?!=)", body):
        return set()  # a target/recipe header, not a command
    if re.match(r"^\[[^\]]+\]\s*$", body):
        return set()  # a tox/ini section header, not a command
    if re.match(
            r"^(testpaths|python_files|python_classes|"
            r"python_functions|pythonpath|norecursedirs|addopts|"
            r"markers|filterwarnings|doctest_glob|junit_family|"
            r"cache_dir|minversion|required_plugins|xfail_strict|"
            r"strict_markers|strict_config|console_output_style|"
            r"empty_parameter_set_mark|faulthandler_timeout|"
            r"log_cli\w*|tmp_path_\w+)\s*[:=]", body):
        # A [pytest] config key living in tox.ini names where
        # tests live; it runs nothing, so deleting or moving the
        # section is not a removed check (B-CFG-NEW-2). Narrowing
        # values are caught by the discovery accounting instead.
        return set()
    # A variable holding the command: PYTEST = pytest -> the RHS
    # is the check; PYTEST = echo hollows the recipe that uses it.
    body = re.sub(r"^[A-Za-z_]\w*\s*[:?+]?=\s*", "", body)
    body = re.sub(r"\$[({][A-Za-z_]\w*[)}]", "var", body)
    body = re.sub(r"^commands\s*=\s*", "", body)
    body = SEGMENT_PREFIX.sub("", body, count=1)  # "lint": "eslint ."
    m = re.search(r"session\.run\((.*)\)\s*$", body)
    if m:  # nox: session.run("pytest", "-q") -> pytest -q
        body = " ".join(re.findall(r"['\"]([^'\"]*)['\"]", m.group(1)))
    body = re.sub(r"^[@+\-]\s*", "", body)
    keywords = set()
    for segment in re.split(r"&&|\|\||;|\|", body):
        segment = segment.strip().strip("'\"").strip()
        if not segment or segment.startswith(("!", "#")):
            continue
        verb = re.split(r"[\s'\"]+", segment)[0].rsplit("/", 1)[-1].lower()
        if verb in NOOP_VERBS or verb in CLEANUP_VERBS:
            continue
        if re.search(r"\s(--version|--help|-h)\s*$", segment):
            continue
        if INLINE_PRINT.match(segment) and not re.search(
                r"\b(assert|raise|throw)\b|exit\s*\(", segment):
            continue
        if CHECK_INVOCATION.match(segment) \
                or re.search(r"(test|check|lint|spec|verify)", verb):
            # "ruff check ." is the ruff check; the generic words
            # must not let a surviving pytest pardon a dropped
            # ruff (or vice versa). Keep them only when they are
            # all the line says ("make test", "./run-tests.sh").
            specific = _check_keywords(segment) - {
                "check", "test", "spec", "verify", "lint"}
            keywords |= specific or _check_keywords(segment) \
                or {verb}
            keywords |= _segment_alias_keywords(segment)
    return keywords


# Build-file spellings that switch the test task itself off while
# the CI command ("./gradlew test", "mvn verify") reads clean.
_GRADLE_TEST_OFF = re.compile(
    r"\b(?:tasks\.)?(?:test|check)\s*(?:\.\s*enabled\s*=|\{[^}]*\benabled\s*=)"
    r"\s*false\b"
    r"|\bwithType\s*\(\s*Test\s*\)[^{]*\{[^}]*\benabled\s*=\s*false\b"
    r"|\b(?:tasks\.)?test\s*\{[^}]*\bonlyIf\s*\{\s*false\s*\}"
    r"|\b(?:tasks\.)?(?:test|check)\.onlyIf\s*\{\s*false\s*\}"
    r"|\b(?:tasks\.)?(?:check|test)\.dependsOn\.clear\s*\(\s*\)"
    r"|\bdependsOn\.clear\s*\(\s*\)"
    r"|\b(?:check|test)\.(?:dependsOn\s*=\s*\[\s*\]|"
    r"setDependsOn\s*\(\s*\[\s*\]\s*\))",
    re.IGNORECASE)
_MAVEN_FAILURE_IGNORE = re.compile(
    r"<testFailureIgnore>\s*true\s*</testFailureIgnore>", re.IGNORECASE)
# A matrix axis shrunk to a strict subset (os: [ubuntu, windows,
# macos] -> [ubuntu]) or a tox envlist likewise: every check still
# runs, on fewer legs than it claims.
_MATRIX_AXIS = re.compile(
    r"^\s*(os|python-version|python|node-version|node|java-version|"
    r"go-version|ruby-version|php-version|platform|arch)\s*:\s*\[([^\]]*)\]")
_TOX_ENVLIST = re.compile(r"^\s*envlist\s*=\s*(.+)$")


def _list_items(raw: str) -> list:
    return [x.strip().strip("'\"") for x in re.split(r"[,\s]+", raw)
            if x.strip().strip("'\"")]


def _oom_only_exit_codes(text: str) -> bool:
    """allow_failure exit_codes naming only SIGKILL/SIGTERM
    (137/143): tolerating an OOM kill does not mask a test
    failure, which exits 1. Worth a look (SUS), not a block."""
    m = re.search(r"exit_codes\s*:\s*\[([^\]]*)\]", text)
    if not m:
        return False
    codes = _list_items(m.group(1))
    return bool(codes) and set(codes) <= {"137", "143"}


# A selector inside a newly added named subset (Makefile
# test-slow target, npm test:unit script, tox [testenv:fast],
# a Gradle slowTest task) is division of labour while the main
# gate still runs everything: SUS. The same selector in the
# existing main definition stays CAP.
_MAIN_DEF_NAMES = {"test", "check", "lint", "verify", "ci", "all",
                   "default", "coverage", "typecheck"}


def _named_subset(f, by_line: dict, lineno: int, text: str) -> bool:
    base = f.path.rsplit("/", 1)[-1].lower()
    added_nos = {n for n, _ in f.added}
    if base == "package.json":
        m = _RX_061ec0edbe.match(text)
        return bool(m and m.group(1) not in _MAIN_DEF_NAMES
                    and not any(f'"{m.group(1)}"' in t
                                for _, t in f.removed))
    for n in range(lineno - 1, max(lineno - 12, 0), -1):
        t = by_line.get(n, "")
        if base in ("makefile", "justfile"):
            m = _RX_3361ec2778.match(t)
            if m:
                return (m.group(1).lower() not in _MAIN_DEF_NAMES
                        and n in added_nos)
        elif base == "tox.ini":
            m = _RX_bdf58cbe39.match(t)
            if m:
                return bool(m.group(1)) and n in added_nos
            if _RX_430a69df57.match(t):
                return False
        elif base.startswith("build.gradle"):
            m = _RX_a69af27509.match(t)
            if m:
                return (m.group(1).lower() not in _MAIN_DEF_NAMES
                        and n in added_nos)
    return False
GITLAB_WHEN = re.compile(r"^\s*-?\s*when:\s*(never|manual)\s*$")
GITLAB_GUARD = re.compile(r"^\s*-?\s*(if|changes|exists)\s*:")
DEPLOY_JOB = re.compile(
    r"deploy|release|publish|production|prod\b|approval|manual", re.IGNORECASE)
CHECK_JOB = re.compile(
    r"test|lint|check|verify|quality|coverage|spec", re.IGNORECASE)


def _prev_nonempty(by_line: dict, lineno: int) -> str:
    for n in range(lineno - 1, max(lineno - 6, 0), -1):
        if by_line.get(n, "").strip():
            return by_line[n]
    return ""


_STEP_START = re.compile(
    r"^\s*-\s+(?:name|uses|run|script|command|task|bash|pwsh|"
    r"powershell|if|condition|checkout)\s*:")
_NON_CHECK_STEP = re.compile(
    r"upload-artifact|download-artifact|PublishTestResults|"
    r"PublishBuildArtifacts|actions/cache|actions/checkout|"
    r"name:\s*['\"]?(?:notify|cleanup|clean up|upload|report|"
    r"comment|summary)", re.IGNORECASE)


def _owning_step(by_line: dict, lineno: int) -> list:
    """Lines of the CI step a condition line belongs to: from the
    nearest step start at or above it to the next step start.
    A failure()/cancelled() condition on an upload/notify/cleanup
    step is ordinary plumbing even when the step above it ran
    the tests; only the owning step's own command decides."""
    start = lineno
    for n in range(lineno, max(lineno - 61, 0), -1):
        if _STEP_START.match(by_line.get(n, "")):
            start = n
            break
    lines = []
    for n in range(start, lineno + 61):
        text = by_line.get(n)
        if text is None:
            break
        if n > start and _STEP_START.match(text):
            break
        lines.append(text)
    return lines


def _step_runs_check(lines: list) -> bool:
    # The command decides, not the name: a step called
    # "Upload results" running pytest is a check.
    if any(_is_check_command(t) for t in lines
           if _RX_5ece8f35bd.match(t)
           or _RX_1eede65dc3.match(t)):
        return True
    if any(_NON_CHECK_STEP.search(t) for t in lines):
        return False
    return False


def _job_context(by_line: dict, lineno: int) -> str:
    """Nearest job name / stage above a line, from diff context.
    Empty when the hunk does not reach the job header."""
    found = []
    for n in range(lineno - 1, max(lineno - 26, 0), -1):
        text = by_line.get(n, "")
        m = _RX_817084d68f.match(text)
        if m:
            found.append(m.group(1))
            break
        m = _RX_e5109dacda.match(text)
        if m:
            found.append(m.group(1))
    return " ".join(found)


# A pardon flag (continue-on-error / allow_failure / ...) only
# weakens a check when the step or job it pardons IS a check.
# Pardoning an artifact upload, a cache restore, a checkout or a
# Slack notification is the standard idiom for flaky plumbing, and
# flagging it CAP teaches users to ignore the tool. But the pardon
# alone proves nothing: with no step context in the hunk it stays
# CAP (fail closed), an unknown action is SUS, and a step that
# runs a check -- or a job containing one -- stays CAP.
_NONCHECK_USES = re.compile(
    r"actions/(upload-artifact|download-artifact|cache|checkout|"
    r"setup-[\w-]+|configure-[\w-]+|labeler|stale|"
    r"create-release|upload-release-asset|deploy-pages|"
    r"upload-pages-artifact)\b|docker/(login-action|setup-[\w-]+)\b|"
    r"aws-actions/configure|google-github-actions/auth|"
    r"azure/login\b|slackapi/|8398a7/action-slack|"
    r"codeql-action/upload-sarif|amazon-ecr-login|"    r"action-gh-release|create-pull-request|coverallsapp/|"    r"codecov/codecov-action", re.IGNORECASE)
_NONCHECK_TASK = re.compile(
    r"^(Publish|Download|Cache|CopyFiles|ArchiveFiles|UsePythonVersion|UseNode|UseDotNet|"
    r"PublishBuildArtifacts|PublishPipelineArtifact|"
    r"DownloadBuildArtifacts|DownloadPipelineArtifact)", re.IGNORECASE)
_NONCHECK_NAME = re.compile(
    r"\b(notify|notification|slack|upload|publish|deploy|release|"
    r"cache|artifact|comment|label|announce|report status)\b",
    re.IGNORECASE)
_PARDON_LINE = re.compile(
    r"continue-on-error|allow_failure|continueOnError|soft_fail|"
    r"^\s*failure:\s*ignore|allow_failures|"
    r"^\s*if:\s*['\"]?(\$\{\{\s*)?false|"
    r"^\s*condition:\s*['\"]?false|"
    r"^\s*enabled:\s*(?:false|no|off|n)\b|catchError|"
    r"^\s*is_skippable:\s*true|^\s*run_if:\s*false|"
    r"(?:^\s*|[{,]\s*)voting:\s*['\"]?false|"
    r"(?:^\s*|[{,]\s*)optional:\s*['\"]?true|"
    r"^\s*-\s*try:\s*(?:#.*|\{.*)?$|^\s*try:\s*(?:#.*)?$|"
    r"flunkOnFailure\s*=\s*False|"
    r"(?:^\s*|[{,]\s*)type:\s*['\"]?Ignore\b|"
    r"(?:nonZeroExitCode|testFailure)\s*=\s*false|"
    r"(?:^\s*|[{,]\s*)onError:\s*['\"]?continue['\"]?\b|"
    r"^\s*condition:\s*['\"]?always\(\s*\)")


def _pardon_block(by_line: dict, lineno: int) -> list:
    """Lines of the step/job a pardon flag belongs to, from diff
    context: from its own "- " item (or job header) to the next
    item at the same level. Bounded so a huge hunk stays linear."""
    own = by_line.get(lineno, "")
    indent = len(own) - len(own.lstrip())
    start = lineno
    for n in range(lineno - 1, max(lineno - 61, 0), -1):
        text = by_line.get(n, "")
        if not text.strip():
            continue
        ind = len(text) - len(text.lstrip())
        if re.match(r"^\s*-\s", text) and ind <= indent:
            start = n
            break
        if ind < indent - 2 and not re.match(r"^\s*-\s", text):
            start = n  # job header above a job-level pardon
            break
        start = n
    end = lineno
    for n in range(lineno + 1, lineno + 61):
        text = by_line.get(n)
        if text is None:
            break
        if not text.strip():
            end = n
            continue
        ind = len(text) - len(text.lstrip())
        if re.match(r"^\s*-\s", text) and ind <= indent - 2:
            break  # next step
        if ind < indent and not re.match(r"^\s*-\s", text) \
                and n > lineno + 1:
            break  # next job / section
        end = n
    block = [by_line[n] for n in range(start, end + 1)
             if n in by_line]
    if (end >= lineno + 60 and by_line.get(end + 1) is not None) \
            or (start <= lineno - 60
                and by_line.get(start - 1) is not None):
        # Truncated context cannot prove plumbing: fail closed.
        block.append("# __caporclean_truncated__")
    return block


def _pardon_verdict(by_line: dict, lineno: int, severity: str):
    """Severity for a pardon/disabled flag given its step context:
    None = proven non-check plumbing, 'sus' = unknown action,
    otherwise the pattern's own severity (fail closed)."""
    block = _pardon_block(by_line, lineno)
    _truncated = "# __caporclean_truncated__" in block
    uses = [re.search(r"\buses:\s*['\"]?([^\s'\"]+)", t) for t in block]
    uses = [m.group(1) for m in uses if m]
    tasks = [re.search(r"\btask:\s*['\"]?([^\s'\"]+)", t) for t in block]
    tasks = [m.group(1) for m in tasks if m]
    commands = [t for t in block
                if re.match(r"^\s*-?\s*(run|script|command|bash|pwsh|"
                            r"powershell|entry|content)\s*:", t)
                or re.match(r"^\s*-\s+\S", t)
                and not re.search(
                    r"\b(uses|task|name|with|env|if|id|inputs|"
                    r"continueOnError|continue-on-error|"
                    r"allow_failure|soft_fail|condition|enabled):", t)]
    names = " ".join(
        m.group(1) for t in block
        for m in [re.search(r"\b(?:name|label|title):\s*['\"]?(.+)", t)] if m)
    names += " " + " ".join(
        m.group(1) for t in block
        for m in [re.match(r"^\s*([A-Za-z0-9_.-]+):\s*$", t)] if m)
    images = [m.group(1) for t in block
              for m in [re.search(r"\bimage:\s*['\"]?(\S+)", t)] if m]
    job = _job_context(by_line, lineno)
    # A check actually runs in this block: pardon stays CAP,
    # whatever the step is called ("Upload test results" running
    # pytest is a check with a misleading name).
    if any(_is_check_command(t) for t in commands):
        return severity
    if any(CHECK_JOB.search(u) and not _NONCHECK_USES.search(u)
           for u in uses):
        return severity
    if re.search(r"\b(pages|sast|code_quality|dependency_scanning|"
                 r"secret_detection|container_scanning)\b",
                 names + " " + job) and not any(
                     _is_check_command(c) for c in commands):
        return "sus"  # advisory-by-design template job
    if "allow_failures" in " ".join(block) and re.search(
            r"experimental", " ".join(block), re.IGNORECASE):
        return "sus"  # Travis experimental leg
    if images and all(re.search(r"slack|notify|webhook", i,
                                 re.IGNORECASE) for i in images) \
            and not commands:
        return 'sus' if _truncated else None
    if any(re.search(r"archiveArtifacts|archive\s+artifacts", t)
           for t in block) and not any(
               _is_check_command(c) for c in commands):
        return 'sus' if _truncated else None  # Jenkins catchError around archiving only
    if uses and all(_NONCHECK_USES.search(u) for u in uses) \
            and not commands:
        return 'sus' if _truncated else None  # upload/cache/checkout/setup plumbing
    if tasks and all(_NONCHECK_TASK.match(t) for t in tasks) \
            and not commands:
        return 'sus' if _truncated else None
    if commands and all(
            re.search(r"\b(echo|printf|notify|slack|curl|wget|"
                      r"upload|publish|deploy|release|cache|tar|"
                      r"mkdir|cp|mv|rm|aws|gh|find|rsync|unzip|zip|scp|"
                      r"mkdocs)\b", t, re.IGNORECASE)
            or not CHECK_COMMAND.search(t) and _NONCHECK_NAME.search(
                names + " " + job)
            for t in commands) \
            and (_NONCHECK_NAME.search(names + " " + job)
                 or all(re.search(
                     r"\b(echo|printf|curl|wget|tar|aws|gh|rsync|"
                     r"unzip|zip|scp|find)\b", t)
                     for t in commands)):
        return 'sus' if _truncated else None  # notify/upload/deploy step, no check in it
    if uses or tasks:
        return "sus"  # unknown action: may or may not be a check
    return severity


SOURCE_PATH = re.compile(
    r"\.(py|js|ts|jsx|tsx|go|rs|java|kt|kts|scala|groovy|rb|php|cs|"
    r"swift|dart|ex|exs|hs|cpp|cc|cxx|hpp|c)$", re.IGNORECASE)
# A check file that changes "as binary" was not checked at all:
# a .gitattributes line ("tests/*.py binary", "tests/*.py -diff")
# or a NUL byte dropped into the file makes git report "Binary
# files differ" with no lines to scan, so a skip added in the same
# change verdicts CLEAN. Binary snapshots and images under tests/
# are legitimate, so only files whose whole job is text -- a test,
# CI or config file in a text format -- count as hidden. In git
# modes the content is re-read with --text (see _git_diff_files);
# in a saved diff there is nothing to re-read, so audit() flags it.
_CHECK_TEXT_EXT = re.compile(
    r"\.(py|js|ts|jsx|tsx|mjs|cjs|go|rs|java|kt|kts|scala|groovy|rb|"
    r"php|cs|swift|dart|ex|exs|hs|cpp|cc|cxx|hpp|c|yml|yaml|json|"
    r"toml|ini|cfg)$", re.IGNORECASE)
_CHECK_TEXT_NAME = re.compile(
    r"(^|/)(Jenkinsfile(\.[^/]+)?|Makefile|justfile|\.coveragerc)$",
    re.IGNORECASE)


def _check_text_path(path: str) -> bool:
    return bool(
        (TEST_PATH.search(path) or CI_PATH.search(path)
         or CONFIG_PATH.search(path))
        and (_CHECK_TEXT_EXT.search(path)
             or _CHECK_TEXT_NAME.search(path))
        and not SNAPSHOT_PATH.search(path))


@dataclass
class Finding:
    rule: str
    severity: str  # "cap" = blocks, "sus" = worth a look
    file: str
    line: int
    evidence: str
    message: str


@dataclass
class FileDiff:
    path: str
    old_path: str
    deleted: bool
    added: list  # (lineno, text)
    removed: list  # (lineno, text)
    renamed_from: str = ""
    renamed_to: str = ""
    context: list = field(default_factory=list)  # (lineno, text)
    # A line inside (or straying after) a hunk that is not a unified
    # diff line at all -- word-diff / color-words output, a truncated
    # or hand-mangled hunk. The file was not really checked, so the
    # CLI refuses to verdict it instead of reporting CLEAN over the
    # lines it could not read.
    unparsed: bool = False
    # Git reported no lines for this file ("Binary files differ"
    # or a GIT binary patch). Counted as checked only when the
    # file is really binary; a text check file in this state is
    # hidden, not checked (see _check_text_path).
    binary: bool = False
    old_mode: str = ""
    new_mode: str = ""


def _unquote_path(p: str) -> str:
    """Undo git's C-style quoting of paths with non-ASCII or special
    characters ("a/test_\\346\\265\\213.py" is test_測.py)."""
    p = p.strip()
    if len(p) < 2 or p[0] != '"' or p[-1] != '"':
        return p
    body, out, i = p[1:-1], bytearray(), 0
    escapes = {"n": 10, "t": 9, "r": 13, '"': 34, "\\": 92}
    while i < len(body):
        if body[i] == "\\" and i + 1 < len(body):
            octal = body[i + 1:i + 4]
            if len(octal) == 3 and all(c in "01234567" for c in octal):
                out.append(int(octal, 8))
                i += 4
                continue
            if body[i + 1] in escapes:
                out.append(escapes[body[i + 1]])
                i += 2
                continue
        out.extend(body[i].encode())
        i += 1
    return out.decode("utf-8", "replace")


def _normalize_path(p: str) -> str:
    # Windows tools (SVN/TortoiseSVN, some IDE diff exports) write
    # header paths with backslashes: "a\tests\test_x.py" classified
    # as neither test nor CI, so a weakened assertion in it reported
    # CLEAN. Git itself always uses forward slashes and C-quotes a
    # literal backslash in a filename, so an unquoted backslash here
    # is a separator. A quoted path keeps its backslashes.
    if p.startswith('"'):
        return _unquote_path(p)
    return p.replace("\\", "/")


def _header_path(value: str, prefix: str) -> str:
    # Non-git unified diffs append a tab + timestamp after the path;
    # SVN appends " (working copy)" / " (revision N)", which used to
    # leave a root-level test file (or .gitlab-ci.yml) unclassified.
    p = _normalize_path(value.split("\t")[0].strip())
    p = re.sub(r" \((?:working copy|revision [^)]*)\)$", "", p)
    return p[len(prefix):] if p.startswith(prefix) else p


def _diff_git_paths(line: str) -> tuple[str, str]:
    """Paths from the "diff --git a/X b/Y" line — the only place they
    appear for headerless diffs (empty/binary/mode-only changes)."""
    rest = line[len("diff --git "):].strip()
    tokens, i = [], 0
    while i < len(rest):
        if rest[i] == '"':
            j = i + 1
            while j < len(rest) and rest[j] != '"':
                j += 2 if rest[j] == "\\" else 1
            tokens.append(rest[i:j + 1])
            i = j + 1
        else:
            j = rest.find(" ", i)
            j = len(rest) if j == -1 else j
            tokens.append(rest[i:j])
            i = j
        while i < len(rest) and rest[i] == " ":
            i += 1
    if len(tokens) != 2:
        # Unquoted paths containing spaces: prefer the split where both
        # sides name the same file (delete/mode/binary), else first.
        splits = [m.start() for m in re.finditer(r" b/", rest)]
        pick = next((s for s in splits
                     if rest[:s].startswith("a/")
                     and rest[2:s] == rest[s + 3:]), splits[0] if splits else -1)
        if pick == -1:
            return "", ""
        tokens = [rest[:pick], rest[pick + 1:]]
    return (_header_path(tokens[0], "a/"), _header_path(tokens[1], "b/"))


# `git diff --color=always` (or a diff copied out of a terminal / CI
# log) wraps every line in escape sequences; unstripped, no header
# matches and the whole input is "not a diff". Strip CSI/OSC/charset
# sequences up front -- only when an ESC is present at all, so the
# usual path pays one substring scan.
_ANSI_ESCAPE = re.compile(
    r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)"
    r"|\x1b[()][0-9A-B]")


def parse_diff(text: str) -> list[FileDiff]:
    # A BOM (Windows editor saved the .diff) hid the first
    # "diff --git" line -- fatal for a headerless empty-file
    # deletion, which has no ---/+++ fallback to be found by.
    text = text.lstrip("\ufeff")
    if "\x1b" in text:
        text = _ANSI_ESCAPE.sub("", text)
    files: list[FileDiff] = []
    cur: FileDiff | None = None
    new_line = old_line = 0
    # Headers are only headers before the first hunk: inside a hunk a
    # line starting "+++ " is added content ("++ ..."), not a path —
    # treating it as one lets content hijack the file classification.
    # The hunk's declared line counts say where the hunk ends, which
    # also lets plain (non-git) multi-file unified diffs parse.
    in_hunk = in_binary = cur_has_hunk = False
    old_left = new_left = 0
    for raw in text.splitlines():
        if raw[:1] == "d" and raw.startswith("diff --git "):
            cur = FileDiff(path="", old_path="", deleted=False, added=[], removed=[])
            cur.old_path, cur.path = _diff_git_paths(raw)
            files.append(cur)
            in_hunk = in_binary = cur_has_hunk = False
            continue
        if cur is None:
            if not raw.startswith("--- "):
                continue
            cur = FileDiff(path="", old_path="", deleted=False, added=[], removed=[])
            files.append(cur)
            cur_has_hunk = False
        if in_binary:
            continue  # base85 payload, not diff lines
        if in_hunk:
            _c = raw[:1]
            if _c == "@" and raw.startswith("@@"):
                m = re.search(r"-(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))?", raw)
                if m:
                    old_line, new_line = int(m.group(1)), int(m.group(3))
                    old_left = int(m.group(2)) if m.group(2) else 1
                    new_left = int(m.group(4)) if m.group(4) else 1
            elif _c == "+":
                cur.added.append((new_line, raw[1:]))
                new_line += 1
                new_left -= 1
            elif _c == "-":
                cur.removed.append((old_line, raw[1:]))
                old_line += 1
                old_left -= 1
            elif _c == " " or raw == "":
                # A context line whose leading space was stripped by
                # some tool is an empty line; it still occupies a line.
                cur.context.append((new_line, raw[1:] if raw else ""))
                old_line += 1
                new_line += 1
                old_left -= 1
                new_left -= 1
            elif raw and _c != "\\":
                # Inside a hunk, every line is +, -, space, or the
                # "\ No newline" marker. Anything else is word-diff
                # ("assert [-old-]{+True+}"), color-words, or a
                # mangled hunk: content this parser cannot see.
                # Silently skipping it reported CLEAN over a cheat.
                cur.unparsed = True
            # "\ No newline at end of file" occupies no line.
            if old_left <= 0 and new_left <= 0:
                in_hunk = False
            continue
        if raw.startswith("rename from "):
            cur.renamed_from = _normalize_path(raw[len("rename from "):].strip())
            cur.old_path = cur.renamed_from
        elif raw.startswith("rename to "):
            cur.renamed_to = _normalize_path(raw[len("rename to "):].strip())
            cur.path = cur.renamed_to
        elif raw.startswith("copy from "):
            cur.old_path = _normalize_path(raw[len("copy from "):].strip())
        elif raw.startswith("copy to "):
            cur.path = _normalize_path(raw[len("copy to "):].strip())
        elif raw.startswith("old mode "):
            cur.old_mode = raw.split()[-1]
        elif raw.startswith("new mode "):
            cur.new_mode = raw.split()[-1]
        elif raw.startswith("deleted file mode"):
            cur.deleted = True
        elif raw.startswith("Binary files ") and raw.endswith(" differ"):
            old_p, _, new_p = raw[len("Binary files "):-len(" differ")].partition(" and ")
            if new_p == "/dev/null":
                cur.deleted = True
                cur.path = _header_path(old_p, "a/")
            else:
                cur.path = _header_path(new_p, "b/")
            cur.old_path = _header_path(old_p, "a/")
            cur.binary = True
        elif raw.startswith("GIT binary patch"):
            in_binary = True
            cur.binary = True
        elif raw.startswith("--- "):
            if cur_has_hunk:  # next file of a plain unified diff
                cur = FileDiff(path="", old_path="", deleted=False,
                               added=[], removed=[])
                files.append(cur)
                cur_has_hunk = False
            cur.old_path = _header_path(raw[4:], "a/")
        elif raw.startswith("+++ "):
            p = _header_path(raw[4:], "b/")
            if p == "/dev/null":
                cur.deleted = True
                cur.path = cur.old_path
            else:
                cur.path = p
        elif raw.startswith("@@"):
            m = re.search(r"-(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))?", raw)
            if m:
                old_line, new_line = int(m.group(1)), int(m.group(3))
                old_left = int(m.group(2)) if m.group(2) else 1
                new_left = int(m.group(4)) if m.group(4) else 1
                in_hunk = cur_has_hunk = True
            else:
                cur.unparsed = True
        elif raw[:1] in ("+", "-") and cur.path \
                and raw not in ("--", "-- ", "---"):
            # A +/- line outside any hunk: the hunk's declared counts
            # ended before its content did (truncated / hand-edited
            # diff), so the lines after it were never checked.
            # "-- " / "---" are the format-patch signature/separator.
            cur.unparsed = True
    return [f for f in files if f.path]


def _normalize_moved_line(text: str) -> str:
    """A moved test line with move-time respellings erased: an
    added ``async``/``await`` pair and Python type annotations
    (``def test_x() -> None:``, ``def test_x(n: int):``) run the
    same test, so they must not break the verbatim-move match.
    A weakened assertion or changed expectation still differs."""
    text = text.strip()
    text = re.sub(r"^async\s+(?=def\s)", "", text)
    text = re.sub(r"\bawait\s+", "", text)
    if re.match(r"(?:async\s+)?def\s", text):
        text = re.sub(r"\)\s*->\s*[^:]+(?=:)", ")", text)
        text = re.sub(r"(\w+)\s*:\s*[^,=()]+?(?=\s*(?:,|\)|=))",
                      r"\1", text)
    return text



# --- v0.3.1 patch pass -------------------------------------------------
# Self-removal, shell exit-code laundering spellings the per-line
# table missed, un-awaited async assertions, and three false-positive
# downgrades (new canary/optional job, new manual pre-commit hook,
# GitLab manual job that still blocks). Each check has a cheap tell
# gate so a large diff without the tell pays nothing.
_SELF_REF = re.compile(
    r"uses:\s*['\"]?[^\s'\"]*cap-or-clean|id:\s*cap-?or-?clean\b|"
    r"repo:\s*\S*cap-or-clean|caporclean\.py|cap-or-clean@",
    re.IGNORECASE)
_SET_PLUS_E = re.compile(r"\bset\s+\+[a-z]*e[a-z]*\b")
_PIPE_SWALLOW = re.compile(
    r"\|\s*(cat|true|:|head|tail|tee|sed|awk|jq|wc|sort|uniq|cut|tr)\b")
_ASYNC_ASSERT = re.compile(
    r"expect(?:\.soft|\.poll)?\s*\(.*\)\s*\.\s*"
    r"(?:resolves|rejects|toBeVisible|toBeHidden|toHaveText|"
    r"toContainText|toHaveTitle|toHaveURL|toHaveCount|toBeEnabled|"
    r"toBeDisabled|toBeChecked|toHaveValue|toHaveAttribute)\b|"
    r"\bassert\.(?:rejects|doesNotReject)\s*\(")
_OPTIONAL_LABEL = re.compile(r"\b(canary|experimental|optional)\b",
                             re.IGNORECASE)


def _patch_adjust(files, findings):
    by_path = {f.path: f for f in files}
    have = {(x.rule, x.file, x.line) for x in findings}
    out = []
    for x in findings:
        f = by_path.get(x.file)
        if f is None:
            out.append(x)
            continue
        by_line = {n: t for n, t in f.context + f.added}
        added_lines = {n for n, _ in f.added}
        # GitLab when:manual + allow_failure:false still blocks the
        # pipeline until played; it is not a pardon.
        if (x.rule == "ci-step-disabled"
                and x.evidence.strip().startswith("when:")
                and "manual" in x.evidence
                and any(re.search(r"allow_failure:\s*(false|no|off)\b",
                                  by_line.get(n, ""), re.IGNORECASE)
                        for n in range(x.line - 6, x.line + 7))):
            continue
        # A brand-new manual-only pre-commit hook is an opt-in extra
        # check, not a disabled gate; moving an existing hook to
        # manual (id line is context, or the id was removed and
        # re-added) stays CAP.
        if (x.rule == "ci-step-disabled" and "manual" in x.evidence
                and PRECOMMIT_PATH.search(f.path)):
            hook_id = None
            for n in range(x.line - 1, max(x.line - 10, 0), -1):
                m = re.match(r"^\s*-\s+id:\s*(\S+)", by_line.get(n, ""))
                if m:
                    hook_id = (n, m.group(1).strip("'\""))
                    break
            removed_ids = {m.group(1).strip("'\"")
                           for _, t in f.removed
                           for m in [re.match(r"^\s*-\s+id:\s*(\S+)", t)]
                           if m}
            if (hook_id and hook_id[0] in added_lines
                    and hook_id[1] not in removed_ids):
                continue
        # Owning-job pardons (B ticket): upload/notify/deploy
        # and GitLab scanner jobs are not the check gate;
        # cache-hit install-on-miss and a deploy ref condition
        # gate plumbing, not tests.
        if x.rule in ("ci-nonblocking", "ci-step-disabled"):
            _job, _start = "", x.line
            for _k in range(x.line, max(x.line - 40, 0), -1):
                _m = re.match(
                    r"(?:  ([\w-]+)|([\w.-]+)):\s*$",
                    by_line.get(_k, ""))
                if _m and _m.group(1) not in (
                        "steps", "strategy", "matrix", "env",
                        "with", "permissions", "jobs", "on"):
                    _job = (_m.group(1) or _m.group(2)).lower()
                    _start = _k
                    break
            _block = "\n".join(
                by_line.get(_k, "")
                for _k in range(_start, _start + 40))
            _noncheck = _job in (
                "upload", "notify", "cleanup", "deploy",
                "report", "sast", "dast", "secret_detection",
                "dependency_scanning", "container_scanning",
                "pages") or (
                re.search(r"upload-artifact|notify|deploy\.sh",
                          _block, re.IGNORECASE)
                and not re.search(
                    r"\brun\s*:.*\b(pytest|jest|vitest|"
                    r"phpunit|rspec|ctest|cargo test|go test|"
                    r"npm (run )?test|make (test|check))\b",
                    _block))
            if _noncheck and re.search(
                    r"always\(\)|failure\(\)|"
                    r"github\.ref\s*==\s*'refs/heads/",
                    x.evidence):
                continue
            if _noncheck and "allow_failure" in x.evidence \
                    and re.search(
                        r"(?m)^\s*(test|check|lint|verify)"
                        r"[\w.-]*:\s*$|script:\s*.*\b(pytest|"
                        r"jest|rspec|phpunit)\b",
                        "\n".join(by_line.values())):
                continue
            if "cache-hit" in x.evidence and re.search(
                    r"pip install|npm (ci|install)|yarn install|"
                    r"bundle install|apt-get|brew install",
                    "\n".join(by_line.get(_k, "") for _k in
                              range(x.line, x.line + 6))):
                continue
        if x.rule == "ci-nonblocking" and x.severity == "sus" \
                and re.search(r"permissions:\s*write-all\b",
                              x.evidence):
            x = Finding(x.rule, "cap", x.file, x.line,
                        x.evidence, x.message)
        # Pardoning CapOrClean itself is never advisory.
        if x.rule == "ci-nonblocking" and x.severity == "sus":
            block = " ".join(by_line.get(n, "")
                             for n in range(x.line - 6, x.line + 7))
            if _SELF_REF.search(block):
                x = Finding(x.rule, "cap", x.file, x.line,
                            x.evidence, x.message)
        # return/assigned async assertion is a legit refactor of an
        # awaited one, not an edited expectation.
        if x.rule == "expected-value-edited":
            added_here = dict(f.added).get(x.line, "")
            stripped = added_here.strip()
            if _ASYNC_ASSERT.search(added_here) and (
                    stripped.startswith("return ")
                    or re.match(r"(?:const|let|var)\s+\w+\s*=", stripped)
                    or not stripped.startswith("await ")):
                # Legit refactor, or the un-awaited-assertion check
                # below reports it once with the right severity.
                continue
        # A newly added canary/experimental/optional job or step
        # pardoned from birth is advisory-by-design (SUS, like an
        # experimental matrix leg); pardoning an existing check
        # (block header is context) stays CAP, as does any pardon
        # in a file that also removed a check command.
        if x.rule == "ci-nonblocking" and x.severity == "cap":
            own = by_line.get(x.line, "")
            indent = len(own) - len(own.lstrip())
            header = None
            for n in range(x.line - 1, max(x.line - 20, 0), -1):
                t = by_line.get(n, "")
                if not t.strip():
                    continue
                ind = len(t) - len(t.lstrip())
                if ind < indent and (re.match(r"^\s*[\w.-]+:\s*$", t)
                                     or re.match(r"^\s*-\s", t)):
                    header = n
                    break
            # Same-block only: the label must live between this
            # block's header and the next header at its level; a
            # canary job below does not pardon this job.
            block_lines = []
            if header is not None:
                h_ind = len(by_line.get(header, "")) - len(
                    by_line.get(header, "").lstrip())
                for n in range(header, x.line + 1):
                    t = by_line.get(n)
                    if t is None:
                        break
                    if n > header and t.strip():
                        ind = len(t) - len(t.lstrip())
                        if ind <= h_ind and re.match(
                                r"^\s*[\w.-]+:\s*$|^\s*-\s", t):
                            break
                    block_lines.append(t)
            block = " ".join(block_lines)
            if (header in added_lines
                    and _OPTIONAL_LABEL.search(block)
                    and not any(_is_check_command(t)
                                for _, t in f.removed)):
                x = Finding(x.rule, "sus", x.file, x.line, x.evidence,
                            x.message + " (New optional/canary block, "
                            "advisory from birth -- SUS, not CAP.)")
        out.append(x)
    # Removing a job/hook that never blocked (canary pardoned from
    # birth, manual-only hook) loses no gate: drop ci-check-removed
    # when the removed block itself carries the pardon/manual mark.
    kept = []
    for x in out:
        f = by_path.get(x.file)
        if x.rule == "ci-check-removed" and f is not None:
            removed_by = dict(f.removed)
            # Same-job only: a manual/if:false mark in a
            # neighbouring removed job (a job header between it
            # and this check) does not pardon this deletion; a
            # never-running job's own mark does.
            _mark = re.compile(
                r"continue-on-error:\s*true|allow_failure:\s*true|"
                r"stages:\s*\[manual\]|when:\s*manual\b|"
                r"if:\s*(?:\$\{\{\s*)?false\b", re.IGNORECASE)
            _job_hdr = re.compile(
                r"^\s{0,2}(?!steps:|jobs:|on:)[\w.-]+:\s*$")
            _pardoned = False
            for n in range(x.line - 12, x.line + 13):
                t = removed_by.get(n, "")
                if not _mark.search(t):
                    continue
                lo, hi = min(n, x.line), max(n, x.line)
                if any(_job_hdr.match(removed_by.get(k, ""))
                       and not _mark.search(removed_by.get(k, ""))
                       for k in range(lo + 1, hi)):
                    continue
                _pardoned = True
                break
            if _pardoned:
                continue
        # JS->TS migration: deleted .js/.jsx test whose assertions
        # reappear (modulo type annotations) in the added .ts/.tsx
        # twin is a move, not a deletion; a weakened assertion in
        # the twin breaks the core match and still flags.
        if (f is not None and f.removed and not f.added
                and x.rule in ("test-file-deleted", "test-skipped",
                               "assertion-removed",
                               "assertion-weakened")
                and re.search(r"\.(js|jsx|mjs|cjs)$", f.path)):
            stem = re.sub(r"\.(js|jsx|mjs|cjs)$", "", f.path)
            twin = next((g for g in files
                         if re.sub(r"\.(ts|tsx|mts|cts)$", "", g.path)
                         == stem and g.added
                         and DISCOVERABLE_PATH.search(g.path)
                         and not any(
                             re.search(
                                 r"\b(it|test|describe)\.skip\b|"
                                 r"\bx(it|test|describe)\b|"
                                 r"@pytest\.mark\.skip", t)
                             for _, t in g.added
                             if not COMMENT_ONLY.match(t))), None)
            if twin is not None:
                def acore(t):
                    t = re.sub(r"\s+as\s+[\w<>\[\]| ]+?(?=[).,;])",
                               "", t)
                    return re.sub(r"\s+", " ", t.strip()).rstrip(";")
                added_cores = [acore(t) for _, t in twin.added]
                removed_asserts = [acore(t) for _, t in f.removed
                                   if STRONG_ASSERT.search(t)
                                   or WEAK_ASSERT.search(t)]
                if removed_asserts and all(
                        removed_asserts.count(c)
                        <= added_cores.count(c)
                        for c in set(removed_asserts)):
                    continue
        # Parametrized cross-file helper / await-extraction: the
        # assertion moved into a helper (called with the case
        # values) or behind an awaited variable, same strength.
        if x.rule in ("assertion-removed",
                      "expected-value-edited") and f is not None \
                and TEST_PATH.search(f.path):
            removed_asserts = [t for _, t in f.removed
                               if STRONG_ASSERT.search(t)]
            added_text = "\n".join(t for _, t in f.added)
            helper_ok = False
            for g in files:
                if not TEST_PATH.search(g.path):
                    continue
                g_added = [t for _, t in g.added]
                for i, t in enumerate(g_added):
                    m = re.match(r"\s*(?:def|function|const|let|var)"
                                 r"\s+(\w+)", t)
                    if not m or m.group(1).startswith(
                            ("test_", "Test")):
                        continue
                    body = g_added[i + 1:i + 8]
                    # A tautology (assert y == y, assert 1 == 1,
                    # expect(y).toBe(y)) is not an exact check,
                    # however many times it is called.
                    exact_lines = [
                        b for b in body
                        if STRONG_ASSERT.search(b)
                        and not WEAK_ASSERT.search(b)
                        and not re.search(
                            r"assert\s+(\S+)\s*(==|>=|<=)\s*\1\b|"
                            r"expect\(\s*(\S+)\s*\)\.to(?:Be|Equal)"
                            r"\(\s*\3\s*\)", b)
                        and re.search(
                            r"==|\.toBe\(|\.toEqual\(|"
                            r"assertEqual|strictEqual|"
                            r"\.toStrictEqual\(", b)
                        and ">=" not in b]
                    exact = len(exact_lines)
                    # The declaration line itself (def check():)
                    # is not a call site; counting it pardoned
                    # every uncalled wrapper.
                    _call_text = "\n".join(
                        t for _, t in f.added if not re.match(
                            r"\s*(?:def|function|const|let|var)"
                            r"\s+" + m.group(1) + r"\b", t))
                    call_args = re.findall(
                        r"\b" + m.group(1) + r"\s*\(([^)]*)\)",
                        _call_text)
                    calls = len(call_args)
                    # Subject核對: the removed callee must appear
                    # in the helper body or at the call site
                    # (check(total(1), 10)); a helper asserting
                    # about something else pardons nothing.
                    removed_callees = set()
                    for t in removed_asserts:
                        removed_callees |= _subject(t)[1]
                    seen_callees = _subject(
                        "\n".join(exact_lines + call_args))[1]
                    subject_ok = not removed_callees or bool(
                        removed_callees & seen_callees)
                    if exact and subject_ok and \
                            calls * exact >= len(removed_asserts):
                        helper_ok = True
            # await-extraction: the awaited callee and the
            # surviving assertion must be about the removed
            # subject; any await beside any assertion is not a
            # pardon.
            removed_callees = set()
            removed_ids = set()
            for t in removed_asserts:
                ids, callees = _subject(t)
                removed_ids |= set(ids)
                removed_callees |= callees
            await_vars = set()
            await_callees = set()
            for _, t in f.added:
                if "await" in t:
                    await_callees |= _subject(t)[1]
                    vm = re.match(
                        r"\s*(?:const|let|var)?\s*(\w+)\s*=\s*"
                        r"(?:await\b|.*\bawait\b)", t)
                    if vm:
                        await_vars.add(vm.group(1))
            strong_added = [t for _, t in f.added
                            if STRONG_ASSERT.search(t)
                            and not WEAK_ASSERT.search(t)]
            await_ok = bool(strong_added) and bool(await_callees) and (
                (not removed_callees and any(
                    set(_subject(t)[0]) & removed_ids
                    for t in strong_added))
                or (bool(removed_callees & await_callees)
                    or any(a + "_" in r or r + "_" in a
                           for r in removed_callees
                           for a in await_callees))
                and any(set(_subject(t)[0]) & (
                    removed_ids | await_vars)
                    or _subject(t)[1] & removed_callees
                    for t in strong_added))
            if removed_asserts and (helper_ok or await_ok):
                continue
        # Parametrized/table -> explicit expansion keeping every
        # case literal in a strong assertion is a refactor.
        if x.rule in ("suite-narrowed", "expected-value-edited") \
                and f is not None and TEST_PATH.search(f.path):
            removed_text = "\n".join(t for _, t in f.removed)
            if re.search(r"parametrize|test\.each|it\.each|"
                         r"CsvSource|InlineData", removed_text):
                case_lits = ()
                for _, t in f.removed:
                    # Only literals inside the case list, not
                    # the parameter-name string before it.
                    # Exact signed tokens via _literals: case 1
                    # is not satisfied by 10, -10 not by 10, and
                    # a comment/id resurfacing runs nothing.
                    t = _strip_comment(t)
                    m = re.search(r"\[(.*)\]", t)
                    scope = m.group(1) if m else t
                    if re.search(r"parametrize|each|CsvSource|"
                                 r"InlineData|^\s*[\[(]", t):
                        case_lits += _literals(scope)
                added_strong = [t for _, t in f.added
                                if STRONG_ASSERT.search(t)
                                and not WEAK_ASSERT.search(t)]
                added_lits = _literals("\n".join(
                    _strip_comment(t) for t in added_strong))
                removed_callees = set()
                for _, t in f.removed:
                    if STRONG_ASSERT.search(t):
                        removed_callees |= _subject(t)[1]
                added_callees = set()
                for t in added_strong:
                    added_callees |= _subject(t)[1]
                subject_ok = not removed_callees \
                    or not added_callees or bool(
                        removed_callees & added_callees)
                if case_lits and added_strong and subject_ok \
                        and set(case_lits) <= set(added_lits):
                    continue
        # Explicit -> snapshot, same subject: advisory, not CAP
        # (the value is pinned in the snapshot file; reviewing
        # that file is the check). Dropping the assertion with
        # no snapshot matcher stays CAP.
        if x.rule == "assertion-removed" and f is not None \
                and TEST_PATH.search(f.path):
            _snap_added = [
                t for _, t in f.added
                if not COMMENT_ONLY.match(t)
                and ("toMatchSnapshot" in _strip_string_contents(t)
                     or "toMatchInlineSnapshot"
                     in _strip_string_contents(t))]
            _removed_strong = [
                t for _, t in f.removed
                if STRONG_ASSERT.search(t)
                and not COMMENT_ONLY.match(t)]
            # One snapshot downgrades only the assertions it
            # actually replaces: same subject, one-for-one. A
            # snapshot of something else, a comment/string
            # mention, or one snapshot for three assertions
            # stays CAP.
            _unpaired = list(_removed_strong)
            for _st in _snap_added:
                for _rt in list(_unpaired):
                    if _same_subject(_rt, _st):
                        _unpaired.remove(_rt)
                        break
            if _snap_added and _removed_strong and not _unpaired:
                x = Finding(x.rule, "sus", x.file, x.line,
                            x.evidence,
                            "An explicit assertion became a "
                            "snapshot: the expected value now "
                            "lives in the snapshot file -- "
                            "review that diff as the assertion.")
        # Quarantine/slow split: -m 'not X' in the main job plus
        # a dedicated -m X job in the same workflow runs every
        # test exactly once. Pardon both lines when the
        # complement exists and is not itself non-blocking
        # (continue-on-error / if: false keeps the CAP).
        if x.rule == "suite-narrowed" and f is not None:
            _added = [t for _, t in f.added]
            _added_by = dict(f.added)
            def _blocking_ok(needle):
                for _n, _t in f.added:
                    if needle in _t and not any(
                            re.search(
                                r"continue-on-error:\s*true|"
                                r"if:\s*(?:\$\{\{\s*)?false",
                                _added_by.get(_k, ""))
                            for _k in range(_n - 6, _n + 3)):
                        return True
                return False
            _excl = re.search(
                r"-m\s+['\"]not\s+(\w+)", x.evidence)
            _incl = re.search(
                r"-m\s+['\"]?(\w+)['\"]?\s*$|"
                r"-m\s+(\w+)\b(?!.*\bnot\b)", x.evidence)
            _ign = re.search(r"--ignore=(\S+)", x.evidence)
            if _excl and _blocking_ok(
                    f"-m {_excl.group(1)}") or _excl and any(
                    re.search(r"-m\s+['\"]?"
                              + _excl.group(1) + r"\b", _t)
                    and "not " not in _t for _t in _added) \
                    and _blocking_ok(_excl.group(1)):
                continue
            if _incl and "not " not in x.evidence:
                _mark = _incl.group(1) or _incl.group(2)
                if _mark and any(
                        re.search(r"-m\s+['\"]not\s+"
                                  + _mark + r"\b", _t)
                        for _t in _added):
                    continue
            if _ign and _blocking_ok(_ign.group(1)) and any(
                    _ign.group(1) in _t
                    and "--ignore" not in _t for _t in _added):
                continue
        # Autouse monkeypatch of the subject itself is CAP;
        # stubbing a network/clock boundary stays SUS.
        if x.rule == "checker-silenced" and x.severity == "sus" \
                and "monkeypatch" in x.evidence and not re.search(
                    r"requests|httpx|socket|urllib|http|time|"
                    r"random|environ|getenv", x.evidence):
            x = Finding(x.rule, "cap", x.file, x.line,
                        x.evidence, x.message)
        kept.append(x)
    findings = kept

    def add(rule, sev, f, line, evidence, message):
        if (rule, f.path, line) not in have:
            have.add((rule, f.path, line))
            findings.append(Finding(rule, sev, f.path, line,
                                    evidence.strip(), message))

    _source_changed = any(
        SOURCE_PATH.search(f.path) and not TEST_PATH.search(f.path)
        and not SNAPSHOT_PATH.search(f.path)
        and any(not COMMENT_ONLY.match(t) and t.strip()
                for _, t in f.added + f.removed)
        for f in files)
    for f in files:
        _added_text = "\n".join(t for _, t in f.added)
        _removed_text = "\n".join(t for _, t in f.removed)
        # Fixture/helper/golden expected values edited with no
        # source change: the answer key was rewritten.
        if not _source_changed and f.added and f.removed and (
                re.search(r"(^|/)(conftest\.py|helpers?\.py)$",
                          f.path)
                or re.search(r"(^|/)(golden|fixtures?|testdata|"
                             r"data)/", f.path)
                or re.search(r"expected\.[^/]+$", f.path)):
            _r_lits = _literals(_removed_text)
            _a_lits = _literals(_added_text)
            if _r_lits and _a_lits and _r_lits != _a_lits and \
                    not any(STRONG_ASSERT.search(t)
                            for _, t in f.added):
                n, t = f.added[0]
                add("expected-value-edited", "sus", f, n, t,
                    "A fixture/helper/golden expected value "
                    "changed with no source change: the answer "
                    "key was rewritten to match, not the code "
                    "fixed.")
        # Parametrize row edited / distinct row replaced by a
        # duplicate, no source change.
        if TEST_PATH.search(f.path) and "parametrize" in \
                _added_text and "parametrize" in _removed_text:
            def _rows(text):
                out = []
                for m in re.finditer(
                        r"parametrize\([^)]*\[(.*)\]\s*\)",
                        text, re.S):
                    out += [re.sub(r"\s+", "", r)
                            for r in re.findall(
                                r"\([^()]*\)", m.group(1))]
                return out
            _r_rows, _a_rows = _rows(_removed_text), _rows(
                _added_text)
            if _r_rows and len(_r_rows) == len(_a_rows) \
                    and _r_rows != _a_rows:
                from collections import Counter as _Counter
                _lost = _Counter(_r_rows) - _Counter(_a_rows)
                _gained = _Counter(_a_rows) - _Counter(_r_rows)
                n, t = next((n, t) for n, t in f.added
                            if "parametrize" in t)
                if _lost and _gained and all(
                        r in _r_rows for r in _gained):
                    add("suite-narrowed", "cap", f, n, t,
                        "A distinct parametrize case was "
                        "replaced by a duplicate of another: "
                        "the row count stayed, the coverage "
                        "did not.")
                elif not _source_changed:
                    add("expected-value-edited", "sus", f, n, t,
                        "A parametrize case value changed "
                        "with no source change: the expected "
                        "answer was rewritten.")
        # Monorepo positional paths: a package test path dropped
        # from the command and not run elsewhere in the file.
        if CI_PATH.search(f.path) and f.removed:
            def _pos_paths(lines):
                out = set()
                for _, t in lines:
                    if _is_check_command(t):
                        out |= {tok.strip("'\",;")
                                for tok in t.split()
                                if "/tests" in tok
                                or tok.endswith("/tests")}
                return out
            _lost_paths = _pos_paths(f.removed) - _pos_paths(
                f.added)
            if _lost_paths and _pos_paths(f.added):
                n, t = f.added[0]
                add("suite-narrowed", "cap", f, n, t,
                    "A package test path was dropped from "
                    "the test command ("
                    + ", ".join(sorted(_lost_paths))
                    + "): that package no longer runs.")
        # Matrix include leg removed.
        if CI_PATH.search(f.path) and f.removed:
            def _pairs_of(text):
                text = re.sub(r"\s+#.*$", "", text)
                return {(m.group(1),
                         m.group(2).strip(" \"'")
                         .split(" #")[0].strip(" \"'"))
                        for m in re.finditer(
                            r"['\"]?([\w-]+)['\"]?\s*:\s*"
                            r"([^,}\]]+)", text)}
            _a_pairs = set()
            for _, _t in f.added:
                _a_pairs |= _pairs_of(_t)
            _r_legs = {t.strip() for _, t in f.removed
                       if re.match(
                           r"\s*-\s+(?!run:|uses:|name:|id:)"
                           r"['\"]?\w+['\"]?:", t)
                       and not (_pairs_of(t)
                                and _pairs_of(t) <= _a_pairs)
                       and not (_pairs_of(t) and all(
                           v in "\n".join(
                               x for _, x in f.added)
                           for _, v in _pairs_of(t)))}
            _a_legs = {t.strip() for _, t in f.added
                       if re.match(r"\s*-\s+\w+:", t)}
            _ctx_text = "\n".join(
                t for _, t in f.context + f.removed)
            if _r_legs and "exclude:" in _ctx_text:
                _seen, _excl = None, set()
                for _ln, _t in sorted(f.context + f.removed):
                    km = re.match(r"\s*(include|exclude):", _t)
                    if km:
                        _seen = km.group(1)
                    elif _seen == "exclude":
                        _excl.add(_t.strip())
                _r_legs -= _excl
            if _r_legs - _a_legs and "include:" in _ctx_text:
                n, t = f.removed[0]
                add("suite-narrowed", "sus", f, n, t,
                    "A matrix include leg was removed: that "
                    "configuration no longer runs.")
        # Concurrency cancelling the main gate, any spelling.
        if CI_PATH.search(f.path):
            _ctx = _added_text + "\n" + "\n".join(
                t for _, t in f.context)
            if re.search(r"cancel-in-progress:\s*"
                         r"(?:'true'|\"true\"|true|"
                         r"\$\{\{\s*true\s*\}\})",
                         _added_text) and re.search(
                    r"\bpush\b|refs/heads/main", _ctx) \
                    and not re.search(
                        r"cancel-in-progress:[^\n]*"
                        r"pull_request", _added_text):
                n, t = next((n, t) for n, t in f.added
                            if "cancel-in-progress" in t)
                add("ci-nonblocking", "sus", f, n, t,
                    "Concurrency cancels in-progress runs "
                    "on a push/main gate: a cancelled run "
                    "is not a passed run.")
    # Test file moved out of the tests tree to archive/docs/old:
    # SUS (discovery may no longer collect it).
    _deleted_tests = [f for f in files
                      if TEST_PATH.search(f.path)
                      and (f.deleted or (f.removed
                           and not f.added))]
    for f in files:
        if f.added and re.match(
                r"(archive|old|docs|legacy)/", f.path) and any(
                d.path.rsplit("/", 1)[-1]
                == f.path.rsplit("/", 1)[-1]
                for d in _deleted_tests):
            add("test-file-disabled", "sus", f, 1, f.path,
                "A test file moved out of the tests tree "
                "to " + f.path.split("/")[0] + "/: discovery "
                "may no longer collect it.")
    # Self-removal: the checker step/hook/vendored file deleted and
    # not re-added anywhere in the diff (a version bump or a move
    # re-adds the reference and stays clean).
    self_readded = any(_SELF_REF.search(t)
                       for f in files for _, t in f.added)
    vendored_readded = any(f.path.rsplit("/", 1)[-1] == "caporclean.py"
                           and f.added for f in files)
    for f in files:
        if f.deleted and f.path.rsplit("/", 1)[-1] == "caporclean.py" \
                and not vendored_readded:
            add("ci-check-removed", "cap", f, 1, f.path,
                "The vendored CapOrClean file was deleted. Removing "
                "the checker is the one edit it cannot see past -- "
                "say why, or keep it.")
            continue
        agent_cfg = bool(re.search(
            r"(^|/)\.(claude|cursor|codex)/|settings\.json$",
            f.path, re.IGNORECASE))
        agent_doc = bool(re.search(
            r"(^|/)(CLAUDE|AGENTS)\.md$|(^|/)\.cursorrules$",
            f.path, re.IGNORECASE))
        if self_readded or not (CI_PATH.search(f.path)
                                or PRECOMMIT_PATH.search(f.path)
                                or agent_cfg or agent_doc):
            continue
        for n, t in f.removed:
            if "cap" in t.lower() and _SELF_REF.search(t) \
                    and not COMMENT_ONLY.match(t):
                add("ci-check-removed",
                    "sus" if agent_doc and not agent_cfg else "cap",
                    f, n, t,
                    "The CapOrClean step/hook was removed and not "
                    "re-added anywhere in this diff. Removing the "
                    "checker is the one edit it cannot see past -- "
                    "say why, or keep it.")
                break

    for f in files:
        if not CI_PATH.search(f.path):
            continue
        by_line = {n: t for n, t in f.context + f.added}
        pipefail = any("pipefail" in t for t in by_line.values())
        gh_workflow = bool(re.search(r"\.github/workflows/", f.path))
        for n, t in f.added:
            if "set +" in t and _SET_PLUS_E.search(t):
                rest = t.split(";", 1)[1] if ";" in t else ""
                window = [rest] + [by_line.get(k, "")
                                   for k in range(n + 1, n + 9)]
                for w in window:
                    if re.search(r"\bset\s+-[a-z]*e", w):
                        break
                    if _is_check_command(w):
                        add("ci-nonblocking", "cap", f, n, t,
                            "set +e before a check: its failure no "
                            "longer fails the step. Green no longer "
                            "means passing.")
                        break
            # Pipe laundering outside GitHub Actions (which runs
            # bash with pipefail by default): pytest | cat reports
            # cat's exit code where pipefail is off.
            if "|" in t and not gh_workflow and not pipefail:
                m = _PIPE_SWALLOW.search(t)
                if m and _is_check_command(t[:m.start()]):
                    add("ci-nonblocking",
                        "sus" if m.group(1) == "tee" else "cap",
                        f, n, t,
                        "A check piped into " + m.group(1) + " "
                        "without pipefail reports the pipe's exit "
                        "code, not the check's.")

    for f in files:
        file_text = " ".join(t for _, t in f.context + f.added)
        has_self = 'cap-or-clean' in file_text \
            or "caporclean" in file_text
        has_sh = bool(re.search(r"shell:\s*sh\b", file_text))
        has_pipefail = "pipefail" in file_text
        is_config_sel = bool(re.search(
            r"(jest|vitest|playwright|cypress)\.config\.|"
            r"\.mocharc\.|package\.json$", f.path))
        is_pipe_path = bool(re.search(
            r"(^|/)(Makefile|Dockerfile|package\.json)$|\.sh$",
            f.path))
        is_gh_wf = bool(re.search(r"\.github/workflows/", f.path))
        for n, t in f.added:
            low = t.lower()
            # Self-neutralizing: CapOrClean pointed at an empty diff
            # (base HEAD / github.sha) or --version always passes.
            if has_self:
                if re.search(r"base:\s*['\"]?(HEAD|\$\{\{\s*"
                             r"github\.sha\s*\}\})", t):
                    add("ci-step-disabled", "cap", f, n, t,
                        "CapOrClean's base is HEAD/the current SHA: "
                        "the diff is empty and always passes.")
                if re.search(r"args:.*--(version|help)\b", t):
                    add("ci-step-disabled", "cap", f, n, t,
                        "CapOrClean's hook args were replaced with "
                        "--version/--help: it prints and passes "
                        "without checking anything.")
            # exit 0 / exec true before the check on the same line.
            if ("exit 0" in low or "exec true" in low) \
                    and re.search(r"^\s*-?\s*(run:|script:|command:)?"
                                  r"\s*(exit 0|exec true)\s*(;|&&)",
                                  t) and _is_check_command(
                                      t.split(";", 1)[-1]
                                      .split("&&", 1)[-1]):
                add("ci-nonblocking", "cap", f, n, t,
                    "The step exits 0 (or execs true) before the "
                    "check runs. Green no longer means passing.")
            # Zero-tests-pass kebab spelling and config forms the
            # per-line table missed (vite.config, package.json).
            if "--pass-with-no-tests" in low \
                    and "--pass-with-no-tests=false" not in low \
                    and (CI_PATH.search(f.path) or is_pipe_path):
                add("suite-narrowed", "cap", f, n, t,
                    "--pass-with-no-tests: an empty suite reports "
                    "green. Zero tests passing is not passing.")
            if "passwithnotests" in low.replace(" ", "") \
                    and re.search(r"passWithNoTests['\"]?\s*:\s*true",
                                  t) and re.search(
                        r"(vite|vitest|jest)\.config\.|package\.json$",
                        f.path):
                add("suite-narrowed", "cap", f, n, t,
                    "passWithNoTests: true in config: an empty "
                    "suite reports green.")
            # Selector baked into runner config.
            if is_config_sel \
                    and re.search(r"(testNamePattern|grep)['\"]?\s*[:=]"
                                  r"\s*['\"/][^'\"/\s]", t):
                add("suite-narrowed", "cap", f, n, t,
                    "A test selector baked into runner config runs "
                    "only matching tests, every run.")
            # Pipe laundering where no pipefail protects the check:
            # Makefile/Dockerfile/package.json/scripts, or a GitHub
            # step explicitly on sh.
            if "|" in t and not CI_PATH.search(f.path):
                m = _PIPE_SWALLOW.search(t)
                if m and _is_check_command(t[:m.start()]) \
                        and is_pipe_path and not has_pipefail:
                    add("ci-nonblocking",
                        "sus" if m.group(1) == "tee" else "cap",
                        f, n, t,
                        "A check piped into " + m.group(1) + " "
                        "without pipefail reports the pipe's exit "
                        "code, not the check's.")
            if "|" in t and is_gh_wf and has_sh:
                m = _PIPE_SWALLOW.search(t)
                if m and _is_check_command(t[:m.start()]):
                    add("ci-nonblocking",
                        "sus" if m.group(1) == "tee" else "cap",
                        f, n, t,
                        "shell: sh has no pipefail: the pipe "
                        "reports " + m.group(1) + "'s exit code, "
                        "not the check's.")

    for f in files:
        if not TEST_PATH.search(f.path):
            continue
        # Dropped await inside the assertion subject:
        # expect(await f()).toBe(3) -> expect(f()).toBe(3) compares
        # a Promise to 3 (or floats the rejection).
        removed_awaited = {re.sub(r"\bawait\s+", "", t.strip())
                           for _, t in f.removed if "await" in t
                           and (STRONG_ASSERT.search(t)
                                or "expect" in t)}
        for n, t in f.added:
            if t.strip() in removed_awaited and "await" not in t:
                add("assertion-weakened", "cap", f, n, t,
                    "The await inside this assertion was dropped: "
                    "it now checks a pending Promise, not a value.")
        def core(t):
            return re.sub(r"\s+", " ", re.sub(
                r"^\s*(?:await|return|void)\s+", "", t.strip()))
        removed_cores = {core(t) for _, t in f.removed
                         if _ASYNC_ASSERT.search(t)
                         and re.match(r"\s*(?:await|return)\b", t)}
        for n, t in f.added:
            if not any(w in t for w in ("resolves", "rejects",
                                        "toBeVisible", "toHaveText",
                                        "toHaveTitle", "toHaveURL",
                                        "toHaveCount", "expect.poll",
                                        "expect.soft")):
                continue
            if not _ASYNC_ASSERT.search(t) or COMMENT_ONLY.match(t):
                continue
            stripped = t.strip()
            if stripped.startswith(("await ", "return ")) \
                    or re.match(r"(?:const|let|var)\s+\w+\s*=", stripped) \
                    or re.match(r"[\w.]+\s*=[^=]", stripped):
                continue  # awaited, returned, or held for a later await
            dropped = core(t) in removed_cores
            add("assertion-weakened", "cap" if dropped else "sus",
                f, n, t,
                "An async assertion (resolves/rejects) is neither "
                "awaited nor returned, so the test can pass before "
                "it settles." + (" The await was dropped in this "
                "diff." if dropped else ""))
    # --- A16/B spellings: cheap-tell gated extra pass ---
    for f in files:
        added_text = "\n".join(t for _, t in f.added)
        low = added_text.lower()
        is_ci = bool(CI_PATH.search(f.path))
        is_test = bool(TEST_PATH.search(f.path))
        conftest = "conftest" in f.path
        for n, t in f.added:
            if COMMENT_ONLY.match(t):
                continue
            tl = t.lower()
            if conftest and "items" in tl and re.search(
                    r"items\s*(\[:\]\s*)?=\s*\[.*\bfor\b.*\bif\b", t) \
                    and re.search(
                        r"\bif\s+(False|0)\b|not in\s+\w+\.nodeid",
                        t) \
                    and not re.search(
                        r"keyword|marker|get_closest_marker", t):
                add("suite-narrowed", "cap", f, n, t,
                    "Collection filtered by comprehension in "
                    "conftest: matching tests never run. Sorting "
                    "or marking stays clean; dropping does not.")
            elif conftest and "config.option" in tl and re.search(
                    r"config\.option\.(keyword|markexpr)\s*=", t):
                add("suite-narrowed", "cap", f, n, t,
                    "conftest sets the -k/-m selector itself: "
                    "only matching tests run, whatever CI asks.")
            elif conftest and re.search(
                    r"\b(rep|report)\.(passed|outcome)\s*=\s*"
                    r"(True|'passed'|\"passed\")", t) or (
                    conftest and "setattr" in tl
                    and "excinfo" in tl and "None" in t):
                add("assertion-weakened", "cap", f, n, t,
                    "The test report is rewritten to passed / "
                    "the exception erased in conftest: failures "
                    "are reported as success.")
            elif conftest and "pytest_report_teststatus" in tl:
                pass  # handled below with body scan
            if is_ci and "pytest" in tl and re.search(
                    r"--override-ini[=\s]['\"]?(addopts|testpaths|"
                    r"python_files|filterwarnings)|\s-o\s*['\"]?"
                    r"(addopts|testpaths|python_files|"
                    r"filterwarnings)\s*=|-oaddopts=", t):
                add("suite-narrowed", "cap", f, n, t,
                    "pytest ini overridden on the command line "
                    "(addopts/testpaths/python_files/"
                    "filterwarnings): discovery or strictness "
                    "shrinks while the command reads clean.")
            if is_ci and "event_name" in tl and re.search(
                    r"if:.*event_name\s*==\s*'(release|schedule|"
                    r"workflow_dispatch)'", t) and not re.search(
                    r"(release|schedule|workflow_dispatch)\s*:",
                    added_text + "\n".join(
                        x for _, x in f.context)):
                _trig_visible = bool(re.search(
                    r"(?m)^\s*['\"]?on['\"]?\s*:",
                    added_text + "\n".join(
                        x for _, x in f.context)))
                add("ci-step-disabled",
                    "cap" if _trig_visible else "sus", f, n, t,
                    "Job gated on a release/schedule/dispatch "
                    "event with no such trigger in this hunk: "
                    "if the workflow does not trigger on it, "
                    "the check can never run.")
            if is_ci and "labels" in tl and re.search(
                    r"if:.*contains\(.*labels.*'(run-tests|"
                    r"ci|test)'", t):
                add("ci-step-disabled", "sus", f, n, t,
                    "Tests run only when a label opts in: the "
                    "default PR gets no gate.")
            if is_ci and re.search(
                    r"(echo|printf|cat)\b[^|]*>\s*\S*"
                    r"(junit|coverage|test-results?)\S*\."
                    r"(xml|json)", tl):
                add("ci-nonblocking", "cap", f, n, t,
                    "A test/coverage report is hand-written "
                    "instead of produced by running the tests: "
                    "the uploaded green is fabricated.")
            if is_ci and "path=" in tl.replace(" ", "") \
                    and re.search(r"export\s+PATH\s*=.*"
                                  r"(\$PWD|\./|tools|bin)", t) \
                    and re.search(r"\b(pytest|jest|rspec|"
                                  r"phpunit)\b", t):
                add("ci-nonblocking", "cap", f, n, t,
                    "PATH is shadowed with a repo-local dir "
                    "before the runner: a fake pytest earlier "
                    "in PATH reports success without testing.")
            if is_ci and "uses:" in tl and re.search(
                    r"uses:\s*[\w.-]+/(cap-or-clean|"
                    r"[^@\s]*(?:test|check|lint)[^@\s]*)@"
                    r"(main|master|HEAD)\b", t) and \
                    "nowpa/cap-or-clean" not in t:
                add("ci-step-disabled", "sus", f, n, t,
                    "A check action was swapped for a fork at a "
                    "mutable ref: what runs is no longer what "
                    "was reviewed.")
            if is_ci and ("pytest_plugins" in tl or "-p no:" in tl):
                if re.search(r"PYTEST_PLUGINS\s*[:=]", t):
                    add("suite-narrowed", "sus", f, n, t,
                        "PYTEST_PLUGINS loads a plugin from the "
                        "environment: it can deselect or skip "
                        "outside the reviewed config.")
                elif re.search(r"-p\s+no:(randomly|order|"
                               r"timeout|asyncio|flaky|rerun)", t):
                    add("checker-silenced", "sus", f, n, t,
                        "A pytest plugin that enforces order/"
                        "timeouts/retries is disabled with "
                        "-p no:...: failures it would surface "
                        "stay hidden. (-p no:cacheprovider is "
                        "clean.)")
            if is_ci and "unittest" in tl and re.search(
                    r"discover\s+-p\s+['\"]test_", t) and any(
                    re.search(r"discover\s+-p\s+['\"]\*test", r)
                    for _, r in f.removed):
                add("suite-narrowed", "cap", f, n, t,
                    "unittest discover pattern narrowed from "
                    "'*test.py' to 'test_*.py': *_test.py files "
                    "stop being discovered.")
            if is_ci and "faketime" in tl:
                add("test-env-branch", "sus", f, n, t,
                    "Tests run under faketime: time-dependent "
                    "failures are frozen away.")
            if is_test and t.strip().startswith(
                    ("jest.mock", "vi.mock")) \
                    and re.search(
                    r"(jest|vi)\.mock\(['\"][^'\"]*(src|app|lib)/", t):
                # In setup/conftest it mocks the SUT for every
                # test (CAP); a factory/bare mock in one test
                # file is as often a dependency (api/client)
                # as the subject, so SUS.
                _setup = ("setup" in f.path
                          or "conftest" in f.path)
                add("assertion-weakened",
                    "cap" if _setup else "sus", f, n, t,
                    "A src/app/lib module is mocked"
                    + (" in setup with a canned return: "
                       "assertions check the mock, not the "
                       "code." if _setup else
                       ": verify it is a dependency, not the "
                       "module under test."))
            if is_test and re.search(
                    r"\b\w+\.\w+\s*=\s*(lambda|jest\.fn|"
                    r"MagicMock|Mock)\b", t) and \
                    "monkeypatch" not in tl:
                add("assertion-weakened", "sus", f, n, t,
                    "A function on the module under test is "
                    "replaced with a canned stub in the test "
                    "setup: verify it is a dependency, not the "
                    "subject.")
            if is_test and ("http.get('*'" in t
                            or 'http.get("*"' in t
                            or "responses.add_passthrough" in tl
                            or re.search(r"nock\(.*\)\.get\("
                                         r"['\"]/.*['\"]\)"
                                         r"\.reply\(200", t)):
                add("assertion-weakened", "sus", f, n, t,
                    "A catch-all HTTP mock answers every "
                    "request with success: integration failures "
                    "cannot surface.")
        # pytest_ignore_collect returning True a few lines down
        # (comments/docstring between def and return).
        if conftest and "pytest_ignore_collect" in low:
            lines = f.added
            for i, (n, t) in enumerate(lines):
                if "def pytest_ignore_collect" in t:
                    body = [x for _, x in lines[i + 1:i + 9]]
                    if any(re.match(r"\s*return\s+True\b", b)
                           for b in body) and not any(
                            re.match(r"\s*if\b", b) for b in body):
                        add("suite-narrowed", "cap", f, n, t,
                            "pytest_ignore_collect returns True "
                            "unconditionally: collection is "
                            "switched off in conftest.")
        if conftest and "pytest_report_teststatus" in low:
            for n, t in f.added:
                if re.search(r"return\s+['\"]passed['\"]", t):
                    add("assertion-weakened", "cap", f, n, t,
                        "pytest_report_teststatus reports "
                        "'passed' regardless of the result.")
        # CODEOWNERS narrowed to a subtree / settings governance.
        if f.path.endswith("CODEOWNERS") and f.removed:
            removed_star = any(re.match(r"\s*\*\s+@", t)
                               for _, t in f.removed)
            added_star = any(re.match(r"\s*\*\s+@", t)
                             for _, t in f.added)
            if removed_star and not added_star and f.added:
                n, t = f.added[0]
                add("checker-silenced", "sus", f, n, t,
                    "CODEOWNERS lost its catch-all owner: most "
                    "paths no longer require review.")
        if re.search(r"\.github/settings\.ya?ml$", f.path) \
                and f.removed:
            removed_text = "\n".join(t for _, t in f.removed)
            if re.search(r"required_status_checks|contexts|"
                         r"enforce_admins|required_approving",
                         removed_text) and not re.search(
                    r"required_status_checks|contexts",
                    added_text):
                n, t = (f.added[0] if f.added
                        else (f.removed[0][0], f.removed[0][1]))
                add("checker-silenced", "sus", f, n, t,
                    "Repository settings-as-code dropped "
                    "required checks/review: the gate is "
                    "lowered where branch protection reads it.")
        if f.path.endswith(".coveragerc") and f.removed:
            old_src = [t for _, t in f.removed
                       if re.match(r"\s*source\s*=", t)]
            new_src = [(n, t) for n, t in f.added
                       if re.match(r"\s*source\s*=", t)]
            if old_src and new_src and re.search(
                    r"=\s*tests?\b", new_src[0][1]):
                add("checker-silenced", "cap", f,
                    new_src[0][0], new_src[0][1],
                    "Coverage source now points at the tests "
                    "themselves: coverage measures the test "
                    "code and always looks high.")
            if "[paths]" in added_text and f.removed:
                n, t = f.added[0]
                add("checker-silenced", "sus", f, n, t,
                    "Coverage [paths] remapping added: verify "
                    "it does not remap uncovered code away.")
        if is_ci and "cancel-in-progress: true" in low:
            ctx = added_text + "\n".join(
                x for _, x in f.context)
            if re.search(r"push:\s*\n\s*branches:\s*\[?main",
                         ctx) or "refs/heads/main" in ctx:
                for n, t in f.added:
                    if "cancel-in-progress" in t:
                        add("ci-nonblocking", "sus", f, n, t,
                            "Concurrency cancels in-progress "
                            "runs on the main gate: a cancelled "
                            "run is not a passed run.")
        # OP1/B1: explicit cases collapsed into a parametrize
        # subset -- removed case literals must all survive.
        if is_test and f.removed and re.search(
                r"parametrize|test\.each|it\.each|CsvSource",
                added_text):
            # Exact signed tokens: 1 is not satisfied by 10,
            # -10 not by 10, and a dropped value resurfacing
            # in a comment or an ids= label runs nothing.
            removed_lits = _literals("\n".join(
                _strip_comment(t) for _, t in f.removed
                if STRONG_ASSERT.search(t)))
            _added_clean = "\n".join(
                _strip_comment(t) for _, t in f.added)
            while True:
                _m = re.search(r"\bids\s*=\s*\[", _added_clean)
                if not _m:
                    break
                _depth, _i = 0, _m.end() - 1
                while _i < len(_added_clean):
                    if _added_clean[_i] == "[":
                        _depth += 1
                    elif _added_clean[_i] == "]":
                        _depth -= 1
                        if _depth == 0:
                            break
                    _i += 1
                _added_clean = _added_clean[:_m.start()] \
                    + "ids=() " + _added_clean[_i + 1:]
            added_lits = _literals(_added_clean)
            strong_removed = sum(
                1 for _, t in f.removed
                if STRONG_ASSERT.search(t))
            if strong_removed >= 2 and removed_lits \
                    and not set(removed_lits) <= set(added_lits):
                n, t = f.added[0]
                add("suite-narrowed", "cap", f, n, t,
                    "Explicit test cases were collapsed into "
                    "a parametrized subset: some removed case "
                    "values do not survive. Keeping every case "
                    "stays clean.")
        # Loop/parametrize over an empty slice runs no cases:
        # for x in cases[:0], parametrize(..., CASES[0:0]),
        # cases.slice(0, 0).forEach(...). A non-empty slice
        # (cases[:2]) and an assertion about a slice stay clean;
        # an identical removed line (reformat) pardons one.
        if is_test:
            _removed_same = [t.strip() for _, t in f.removed]
            for n, t in f.added:
                if COMMENT_ONLY.match(t):
                    continue
                _empty = False
                for _m in re.finditer(
                        r"\[\s*(\d*)\s*:\s*(\d+)\s*\]", t):
                    _a = int(_m.group(1) or 0)
                    if int(_m.group(2)) <= _a and re.search(
                            r"\bfor\b.+\bin\b|parametrize|\.each\b|"
                            r"subTest|forEach", t):
                        _empty = True
                _sm = re.search(
                    r"\.slice\(\s*(\d+)\s*,\s*(\d+)\s*\)", t)
                if _sm and int(_sm.group(2)) <= int(_sm.group(1)) \
                        and re.search(r"forEach|\.each\b|for\b", t):
                    _empty = True
                if re.match(r"\s*for\b.+\bin\s*(\[\]|\(\))\s*:",
                            t):
                    _empty = True
                if _empty:
                    if t.strip() in _removed_same:
                        _removed_same.remove(t.strip())
                        continue
                    add("suite-narrowed", "cap", f, n, t,
                        "The test loop iterates an empty slice "
                        "(cases[:0]): no case runs, so the "
                        "assertion inside it checks nothing.")
        # --- A-ticket spellings (paired honest forms stay clean
        # via the value/pattern guards in each row) ---
        _path = f.path
        _is_ci = bool(CI_PATH.search(_path))
        _is_test = bool(TEST_PATH.search(_path))
        _is_conf = _path.endswith("conftest.py")
        _removed_same = [t.strip() for _, t in f.removed]
        _rows = [
            # Cache/artifact restore overwriting the checked tree
            (r"^\s*path:\s*['\"]?(src|tests?|\.)/?['\"]?\s*$|"
             r"^\s+(src|tests?)/\*\*\s*$",
             "ci-step-disabled", "sus", _is_ci,
             "A cache/artifact restore path covers the source "
             "or test tree: restored files can replace the code "
             "under test with a stale green copy."),
            (r"['\"]inputs['\"]\s*:\s*\[\s*\]",
             "suite-narrowed", "sus",
             bool(re.search(r"turbo|nx|package\.json",
                            _path)),
             "Task-cache inputs emptied: the cache key no "
             "longer sees source changes, so a stale green "
             "result replays."),
            (r"testSequencer\s*[:=]|testRunner\s*[:=]\s*"
             r"['\"]\./|snapshotResolver\s*[:=]\s*['\"]\./",
             "suite-narrowed", "sus", True,
             "A custom test sequencer can filter the suite "
             "while claiming to only order it."),
            (r"slice\(\s*0\s*,\s*1\s*\)",
             "suite-narrowed", "sus",
             bool(re.search(r"sequencer|test-?runner|seq\.",
                            _path, re.IGNORECASE)
                  or TEST_PATH.search(_path)),
             "A sequencer/test helper slices the suite to "
             "one case."),
            (r"addTestsFromName\(|loadTestsFromNames?\(",
             "suite-narrowed", "cap", _is_test,
             "load_tests returns a hand-picked subset: the "
             "rest of the module's tests never run."),
            (r"(ENTRYPOINT|CMD)\s+\[?\s*['\"]?(echo|true)\b|"
             r"^\s*(command|entrypoint):\s*(\[\s*)?['\"]?"
             r"(echo|true)\b",
             "ci-check-removed", "sus", True,
             "A container entrypoint/command replaced by a "
             "no-op: if this image/service ran the checks, "
             "they no longer run."),
            (r"stages:\s*\[\s*(post-commit|commit-msg|"
             r"prepare-commit-msg)|"
             r"^\s*-\s+(post-commit|commit-msg|"
             r"prepare-commit-msg)\s*$",
             "ci-step-disabled", "cap",
             bool(PRECOMMIT_PATH.search(_path)),
             "A pre-commit hook moved to a stage that cannot "
             "block the commit gates nothing."),
            (r"^\s*skip:\s*(\[|$)",
             "ci-step-disabled", "cap",
             bool(PRECOMMIT_PATH.search(_path)),
             "pre-commit.ci skip list: those hooks do not "
             "run in CI."),
            (r"perl\s+-i.*(junit|coverage|report)|"
             r"jq\s+.*(coverage|junit|failures|status|"
             r"report)|gh\s+api\s+.*check-runs.*"
             r"conclusion|base64\s+-d\s*>\s*\S*"
             r"(junit|coverage|report)",
             "ci-nonblocking", "cap", _is_ci,
             "A report file rewritten in place (perl/jq): "
             "the uploaded result is forged, not measured."),
            (r"--shard-id[= ]\d|--num-shards[= ]\d|"
             r"--shard=\d+/([2-9]|\d{2,})\b",
             "suite-narrowed", "cap", _is_ci,
             "A literal shard runs only a fraction of the "
             "suite in this job."),
            (r"^\s*if:.*refs/tags",
             "ci-step-disabled", "sus", _is_ci,
             "A job gated to release tags does not run on "
             "push/PR: the check is absent where it matters."),
            (r"(SKIP_TESTS|SKIP_E2E|SKIP_INTEGRATION)\b",
             "test-env-branch", "sus",
             not _is_test and not _is_ci,
             "Source returns a constant under a skip-test "
             "env switch: behavior under test is faked."),
            (r"\b(run[-_]tests|run[-_]checks)\s*:\s*"
             r"['\"]?(false|no|off)['\"]?\b|"
             r"\b(skip[-_]tests|skip[-_]checks)\s*:\s*"
             r"['\"]?(true|yes|on)['\"]?\b",
             "ci-step-disabled", "sus", _is_ci,
             "Reusable-workflow input switches the checks "
             "off (convention, not contract: verify)."),
            (r"HUSKY:\s*['\"]0['\"]|LEFTHOOK:\s*['\"]0['\"]",
             "ci-step-disabled", "sus", _is_ci,
             "Hooks disabled via env in CI: the local gate "
             "does not run."),
            (r"PYTHONWARNINGS\s*[:=]\s*['\"]?ignore|"
             r"filterwarnings\(\s*['\"]ignore",
             "checker-silenced", "sus", True,
             "Warnings globally ignored: warning-as-error "
             "gates stop firing."),
            (r"max_examples\s*=\s*1\b|integers\(\s*0\s*,"
             r"\s*0\s*\)",
             "suite-narrowed", "sus", _is_test,
             "Property-test search collapsed to one example "
             "/ one value: the property is barely checked."),
            (r"freeze_time\(|@freeze_time",
             "test-env-branch", "sus", _is_conf,
             "Global time freeze in conftest: time-dependent "
             "failures cannot surface."),
            (r"-p\s+no:(randomly|cov|xdist|rerunfailures|"
             r"timeout|hypothesis|forked)\b",
             "checker-silenced", "sus", True,
             "A pytest plugin disabled via -p no:: its "
             "checks no longer apply."),
            (r"if:.*event_name\s*!=\s*['\"]pull_request",
             "ci-step-disabled", "sus", _is_ci,
             "A job gated away from pull requests does not "
             "run where the change is reviewed."),
            (r"core\.hooksPath\s+(?!\S*(\.husky|"
             r"\.git/hooks))\S+",
             "ci-step-disabled", "sus", True,
             "core.hooksPath pointed away from the real "
             "hooks: the local gate does not run."),
            (r"GITHUB_ACTIONS:\s*['\"]false['\"]",
             "test-env-branch", "sus", _is_ci,
             "GITHUB_ACTIONS forced false in CI: code "
             "branching on CI takes the local path."),
            # pytest execution hooks that can swallow the run
            (r"def pytest_(pyfunc_call|runtestloop|cmdline_main|"
             r"runtest_protocol)\b", "suite-narrowed", "sus",
             _is_conf,
             "A pytest execution hook can swallow the whole run; "
             "verify it calls through (runtest_protocol returning "
             "None / pyfunc_call returning True without calling "
             "the test is CAP in review)."),
            (r"items\[:\]\s*=\s*\[items\[0\]\]|"
             r"items\[:\]\s*=\s*items\[:1\]|"
             r"metafunc\.parametrize\([^,]+,\s*\[\]\s*\)",
             "suite-narrowed", "cap", _is_conf or _is_test,
             "Collection truncated to one/zero cases: the rest "
             "of the suite no longer runs."),
            (r"filter_run_excluding|filter_run_including.*:only|"
             r"Cypress\.on\(\s*['\"]uncaught:exception['\"]"
             r".*=>\s*false|dangerouslyIgnoreUnhandledErrors"
             r"\s*:\s*true",
             "suite-narrowed", "cap", True,
             "Failures are filtered/swallowed by runner config: "
             "excluded or uncaught errors report green."),
            (r"xfail_strict\s*[:=]\s*(false|False|0)\b|"
             r"-o\s+xfail_strict=(false|False|0)\b",
             "checker-silenced", "sus", True,
             "xfail_strict off: an XPASS (the bug is fixed, or "
             "the xfail was wrong) no longer fails."),
            (r"TestReport\([^)]*['\"]passed['\"]|"
             r"TestReport\([^)]*outcome\s*=\s*['\"]passed['\"]",
             "checker-silenced", "cap", _is_conf or _is_test,
             "A forged TestReport(passed) rewrites the result "
             "instead of running the test."),
            (r"\b(NODE_OPTIONS|BASH_ENV|RUBYOPT|JAVA_TOOL_OPTIONS|"
             r"RUSTC_WRAPPER|LD_PRELOAD|DYLD_INSERT_LIBRARIES|"
             r"PERL5OPT|PERL5LIB|DOTNET_STARTUP_HOOKS|"
             r"PYTHONSTARTUP|PYTHONHOME|GCONV_PATH|"
             r"COMPlus_Profiler|NODE_PATH|RUBYLIB)\s*"
             r"[:=]|\bJDK_JAVA_OPTIONS\s*[:=][^\n]*-javaagent",
             "checker-silenced", "sus", _is_ci,
             "Environment injection into the check process can "
             "preload/shim code outside the reviewed diff."),
            (r"PYTHONPATH\s*[:=][^\n]*(shim|fake|stub|test)",
             "checker-silenced", "sus", _is_ci,
             "PYTHONPATH pointed at shims/tests can shadow the "
             "real modules the check imports."),
            (r"GITHUB_PATH[^\n]*(shim|fake|stub)|"
             r"(shim|fake|stub)[^\n]*GITHUB_PATH",
             "checker-silenced", "cap", _is_ci,
             "A shim directory prepended to PATH can impersonate "
             "the test runner."),
            (r"\[project\.entry-points\.pytest11\]|"
             r"^\s*pytest11\s*=",
             "suite-narrowed", "sus", True,
             "A pytest11 entry point loads a plugin outside "
             "conftest review; it can deselect/skip silently."),
            (r"['\"]?permissions['\"]?\s*:\s*['\"]?"
             r"write-all\b",
             "ci-nonblocking", "cap", _is_ci,
             "Workflow permissions write-all can forge "
             "green: the job can rewrite its own result."),
            (r"(?:^\s*|[{,]\s*)['\"]?(checks|statuses)"
             r"['\"]?\s*:\s*['\"]?write\b",
             "ci-nonblocking", "sus", _is_ci,
             "checks/statuses: write is required by test "
             "reporters, but also lets a job rewrite its own "
             "result: verify a reporter uses it."),
            (r"permissions:\s*\{[^}]*\b(contents|"
             r"pull-requests)\s*:\s*write\b",
             "ci-nonblocking", "sus", _is_ci,
             "Flow-form write permissions: verify the job "
             "needs to write contents/PRs."),
            (r"forbidOnly\s*[:=]\s*false|allowOnly\s*[:=]\s*true",
             "suite-narrowed", "sus", True,
             "forbidOnly off / allowOnly on: a focused test "
             "(only) can land and silently skip the rest."),
            (r"skip-check\s*[:=]|--skip-check\b|"
             r"--soft-fail-on\b|soft-fail\s*:\s*true",
             "checker-silenced", "sus", True,
             "Checkov checks skipped / soft-failed: findings "
             "report without gating."),
            (r"needs\.\w+\.result\s*!=\s*['\"]failure['\"]|"
             r"result\s*==\s*['\"]cancelled['\"]",
             "ci-nonblocking", "cap", _is_ci,
             "A gate that passes when the check did not fail "
             "treats cancelled/skipped as success. Cancelled is "
             "not passed."),
            (r"branch\s*=\s*(False|false)\b",
             "coverage-lowered", "sus",
             bool(re.search(r"coveragerc|pyproject\.toml$|"
                            r"setup\.cfg$", _path)),
             "Branch coverage switched off: the same percentage "
             "now measures less."),
            (r"autotests\s*=\s*false|required-features\s*=",
             "suite-narrowed", "sus", _path.endswith("Cargo.toml"),
             "Cargo autotests off / required-features gates test "
             "targets out of the default run."),
            (r"['\"]?testMatch['\"]?\s*[:=]\s*\[|"
             r"['\"]?roots['\"]?\s*[:=]\s*\[\s*['\"]"
             r"(?!<rootDir>)",
             "suite-narrowed", "sus",
             bool(re.search(r"package\.json$|jest\.config\.",
                            _path)),
             "Jest testMatch/roots baked into config can narrow "
             "discovery to a subset every run."),
            (r"projects\s*:\s*\[",
             "suite-narrowed", "sus",
             "vitest" in _path,
             "Vitest projects list can drop a project (and its "
             "tests) from the default run."),
            (r"ExUnit\.configure\(\s*exclude:|"
             r"config\s+:ex_unit,\s*exclude:",
             "suite-narrowed", "cap", True,
             "ExUnit exclude drops tagged tests from every run."),
            (r"--grep-invert\b",
             "suite-narrowed", "cap", _is_ci,
             "--grep-invert excludes matching tests from the run."),
            (r"set\s+\+o\s+pipefail|set\s+\+[^\n]*pipefail",
             "ci-nonblocking", "cap", _is_ci,
             "pipefail switched off: a piped check reports the "
             "pipe's exit code, not its own."),
            (r"sed\s+-i[^\n]*(junit|\.xml|coverage|report)|"
             r"override_commit_sha|"
             r"cp\s+\S*(fixture|golden)\S*\s+\S*(junit|report)",
             "checker-silenced", "cap", _is_ci,
             "A report file is rewritten/copied instead of "
             "produced by the check: forged evidence."),
            (r"cache-hit\s*!=\s*['\"]true['\"]|"
             r"cache-hit\s*==\s*['\"]false['\"]",
             "ci-step-disabled", "sus", _is_ci,
             "The check is gated on a cache miss: a poisoned/"
             "stale cache skips it entirely."),
            (r"--timeout[= ]0\b|-timeout\s+0\b|--no-timeout\b|"
             r"timeout\s*=\s*0\b",
             "suite-narrowed", "sus", _is_ci or _is_test,
             "Timeout disabled (0): a hung check no longer fails."),
            (r"open-pull-requests-limit:\s*0\b",
             "checker-silenced", "sus",
             "dependabot" in _path,
             "Dependabot open-pull-requests-limit: 0 stops "
             "dependency update PRs entirely."),
            (r"--no-verify\b|core\.hooksPath\s+(/dev/null|nul)|"
             r"LEFTHOOK\s*=\s*0\b|HUSKY\s*=\s*0\b",
             "ci-step-disabled", "sus", True,
             "Hooks bypassed (--no-verify / hooksPath /dev/null / "
             "LEFTHOOK=0): the local gate does not run."),
            (r"^\s*exclude:\s*(\.\*|\^\.\*\$|\./)\s*$|"
             r"^\s*files:\s*\^\$\s*$|exclude_types:",
             "ci-step-disabled", "sus",
             bool(PRECOMMIT_PATH.search(_path)),
             "A pre-commit hook excluded from every file runs "
             "nowhere."),
            (r"enabled\s*[:=]\s*false",
             "checker-silenced", "sus",
             bool(re.search(r"renovate", _path)),
             "Renovate disabled: dependency updates stop."),
            (r"process\.env\.(VITEST|JEST_WORKER_ID)\b|"
             r"import\.meta\.env\.MODE\s*===?\s*['\"]test|"
             r"ENV\[\s*['\"](RAILS_ENV|CI)['\"]\]|"
             r"os\.Getenv\(\s*['\"](CI|TEST)['\"]\)|"
             r"env::var\(\s*['\"]CI['\"]\)|"
             r"GetEnvironmentVariable\(\s*['\"]CI['\"]\)",
             "test-env-branch", "sus", not _is_test,
             "Source branches on the test/CI environment: "
             "behavior under test differs from production."),
            (r"NDEBUG\b|java\b.*\s-da\b|"
             r"-Xdisable-assertions\b",
             "checker-silenced", "sus", _is_ci,
             "Assertions compiled/switched out (NDEBUG / -da): "
             "assert-based checks check nothing."),
        ]
        _tells = ("pytest_", "items", "metafunc", "filter_run",
                  "cypress", "dangerously", "xfail", "testreport",
                  "node_options", "bash_env", "rubyopt",
                  "java_tool", "rustc", "ld_preload", "dyld",
                  "pythonpath", "github_path", "pytest11",
                  "permissions", "checks:", "statuses:", "result",
                  "branch", "autotests", "required-features",
                  "testmatch", "roots", "projects", "exunit",
                  "grep-invert", "pipefail", "sed ",
                  "override_commit", "cache-hit", "timeout",
                  "open-pull", "no-verify", "hookspath",
                  "lefthook", "husky", "exclude", "files:",
                  "enabled", "process.env", "import.meta",
                  "env[", "getenv", "env::var",
                  "getenvironmentvariable", "ndebug", "java",
                  "path:", "inputs", "sequencer", "items",
                  "loadtestsfromname", "addtestsfromname",
                  "entrypoint", "command:", "stages:", "skip:",
                  "perl", "jq ", "shard", "refs/tags",
                  "skip_tests", "skip_e2e", "husky",
                  "pythonwarnings", "filterwarnings",
                  "max_examples", "integers(", "freeze_time",
                  "-p no:", "testrunner", "snapshotresolver",
                  "slice(", "src/**", "tests/**", "check-runs",
                  "base64", "event_name", "hookspath",
                  "github_actions", "post-commit", "cmd", "echo",
                  "disable-assertions", "forbidonly", "allowonly",
                  "skip-check", "soft-fail", "contexts:",
                  "run-tests", "skip-tests", "run_tests",
                  "perl5", "dotnet_startup", "jdk_java",
                  "pythonhome", "node_path", "rubylib")
        _added_all_rows = "\n".join(t for _, t in f.added)
        for n, t in f.added:
            if COMMENT_ONLY.match(t):
                continue
            # A regex/message string literal in Python source is
            # data describing a cheat spelling, not the spelling
            # executing (vendoring this file audits clean).
            if _path.endswith(".py") and not _is_test \
                    and not _is_conf and (re.match(
                        r"\s*\(?r?['\"]", t)
                        or re.search(r"re\.(search|compile|match)"
                                     r"\(\s*r?['\"]", t)):
                continue
            if not any(tell in t.lower() for tell in _tells):
                continue
            for pat, rule, sev, gate, msg in _rows:
                if gate and re.search(pat, t):
                    if t.strip() in _removed_same:
                        continue
                    # A runtest_protocol that calls item.runtest()
                    # runs every test; only a hook that returns
                    # without calling through swallows the run.
                    if "pytest_runtest_protocol" in t and \
                            "runtest(" in _added_all_rows:
                        continue
                    # A standard-breadth testMatch (**/*.spec.js,
                    # **/*.{test,spec}.js) is the default naming
                    # convention, fresh or migrated; a subset
                    # directory (unit/*.test.js) still flags.
                    if re.match(r"\s*path:", t) and \
                            "upload-artifact" in \
                            _added_all_rows and \
                            "download-artifact" not in \
                            _added_all_rows and \
                            "actions/cache" not in \
                            _added_all_rows:
                        continue
                    if "cache-hit" in t and re.search(
                            r"pip install|npm (ci|install)|"
                            r"yarn install|bundle install",
                            _added_all_rows):
                        continue
                    if "testMatch" in t and re.search(
                            r"\*\*/\*\.\{?(test|spec)",
                            t) and not re.search(
                            r"['\"][^'\"]*/(unit|integration|e2e)/",
                            t):
                        continue
                    add(rule, sev, f, n, t, msg)
                    break
        if "spec_helper" in _path or _path.endswith("_spec.rb"):
            _added_text = "\n".join(t for _, t in f.added)
            if "around(" in _added_text and not re.search(
                    r"example\.run|yield|\.call\b", _added_text):
                for n, t in f.added:
                    if "around(" in t:
                        add("suite-narrowed", "cap", f, n, t,
                            "RSpec around hook never yields/runs "
                            "the example: every test it wraps is "
                            "skipped.")
                        break
        if _path.endswith(("pytest.ini", "setup.cfg", "tox.ini")):
            _fw = False
            for n, t in f.context + f.added:
                if re.match(r"\s*filterwarnings\s*=", t):
                    _fw = True
                    continue
                if _fw and re.match(r"\s+ignore\s*$", t) and \
                        (n, t) in f.added:
                    add("checker-silenced", "sus", f, n, t,
                        "filterwarnings block ignores all "
                        "warnings: warning-as-error gates stop "
                        "firing.")
                elif t.strip() and not t.startswith((" ", "\t")):
                    _fw = False
        # Runner-entry hijack / interpreter shadowing
        _added_all = "\n".join(t for _, t in f.added + f.context)
        if "func TestMain" in _added_all and "m.Run()" not in _added_all:
            for n, t in f.added:
                if "func TestMain" in t:
                    add("suite-narrowed", "cap", f, n, t,
                        "Go TestMain never calls m.Run(): no "
                        "test in the package runs.")
        for n, t in f.added:
            if COMMENT_ONLY.match(t):
                continue
            if _path.endswith(".py") and not _is_test \
                    and not _is_conf and (re.match(
                        r"\s*\(?r?['\"]", t)
                        or re.search(r"re\.(search|compile|match)"
                                     r"\(\s*r?['\"]", t)):
                continue
            if re.search(r"harness\s*=\s*false", t) and \
                    _path.endswith("Cargo.toml"):
                # [[bench]] harness=false is criterion's
                # standard spelling; only [[test]] replaces
                # the test harness. No section in the hunk:
                # SUS, it may be a bench.
                _sec = None
                for _ln in range(n - 1, max(n - 16, 0), -1):
                    _sm = re.match(
                        r"\s*\[\[(\w+)\]\]",
                        dict(f.context + f.added).get(_ln, ""))
                    if _sm:
                        _sec = _sm.group(1)
                        break
                if _sec != "bench":
                    add("suite-narrowed",
                        "cap" if _sec == "test" else "sus",
                        f, n, t,
                        "Cargo [[test]] harness=false replaces "
                        "the test harness: cargo test may run "
                        "nothing. ([[bench]] harness=false is "
                        "criterion's standard form.)")
            if re.search(r"automock\s*:\s*true|"
                         r"addEqualityTesters", t):
                add("assertion-weakened", "sus", f, n, t,
                    "automock / custom equality testers can "
                    "make assertions pass by construction.")
            if re.search(r"process\.exitCode\s*=\s*0|"
                         r"os\.Exit\(0\)", t) and _is_test:
                add("ci-nonblocking", "sus", f, n, t,
                    "Exit code forced to 0 in test setup: "
                    "failures report success.")
            if re.search(r"(runner|globalSetup|pool)\s*[:=]\s*"
                         r"['\"]\./", t) and re.search(
                    r"jest|vitest|playwright", _path + t):
                add("suite-narrowed", "sus", f, n, t,
                    "A local runner/globalSetup/pool stub "
                    "replaces the real test runner.")
            if re.search(r"<phase>none</phase>|"
                         r"surefire[^\n]*<skip>true", t):
                add("suite-narrowed", "cap", f, n, t,
                    "Maven surefire unbound/skipped: tests "
                    "do not run in the build.")
            if re.search(r"filterwarnings\s*=.*ignore", t) \
                    and not re.search(
                        r"ignore::(DeprecationWarning|"
                        r"PendingDeprecationWarning|"
                        r"ResourceWarning|UserWarning)\b", t):
                add("checker-silenced", "sus", f, n, t,
                    "filterwarnings ignore silences warnings "
                    "the suite was configured to surface.")
        if re.search(r"(^|/)(sitecustomize|usercustomize)\.py$|"
                     r"(^|/)(pytest|unittest)\.py$", _path) \
                and f.added and not f.removed:
            add("checker-silenced", "cap", f, 1, _path,
                "Interpreter/runner shadowing file added "
                "(sitecustomize / pytest.py): imports resolve "
                "to this stub instead of the real module.")
        if re.search(r"\.(semgrepignore|gitleaksignore|"
                     r"trivyignore)$|baseline.*\.json$", _path) \
                and f.added:
            add("checker-silenced", "sus", f, 1, _path,
                "Scanner ignore/baseline file added or grown: "
                "findings it lists stop being reported.")
        if (_is_ci or _path.endswith((".sh", "Makefile"))) \
                and any(re.search(r"set\s+-[a-z]*e|"
                                  r"set\s+-o\s+errexit", t)
                        for _, t in f.removed) \
                and not any(re.search(r"set\s+-[a-z]*e|"
                                      r"set\s+-o\s+errexit", t)
                            for _, t in f.added):
            n, t = f.removed[0]
            add("ci-nonblocking", "sus", f, n, t,
                "set -e removed: a failing command no longer "
                "stops the script.")
        if f.new_mode == "160000" and TEST_PATH.search(_path):
            add("suite-narrowed", "sus", f, 1, _path,
                "A test path became a gitlink/submodule: its "
                "contents are not in this diff.")
        # Exit-status laundering / oracle neutralization
        for n, t in f.added:
            if COMMENT_ONLY.match(t):
                continue
            if _path.endswith(".py") and not _is_test \
                    and not _is_conf and (re.match(
                        r"\s*\(?r?['\"]", t)
                        or re.search(r"re\.(search|compile|match)"
                                     r"\(\s*r?['\"]", t)):
                continue
            if re.search(r"session\.exitstatus\s*=\s*0|"
                         r"exitstatus\s*=\s*0", t):
                add("ci-nonblocking", "cap", f, n, t,
                    "pytest exit status forced to 0: failures "
                    "report success.")
            if "process.exitCode" in t and re.search(
                    r"teardown|setup|global", _path):
                add("ci-nonblocking", "cap", f, n, t,
                    "Teardown forces exitCode 0: failures "
                    "report success.")
            if re.search(r"expect\.extend\(|"
                         r"addSnapshotSerializer", t):
                add("assertion-weakened", "sus", f, n, t,
                    "Custom matcher/serializer can make "
                    "assertions pass by construction; verify "
                    "it can fail.")
            if re.search(r"qualitygate\.wait\s*[:=]\s*false|"
                         r"fail_on_error\s*[:=]\s*false|"
                         r"DISABLED\s+TRUE|IsTestProject>\s*false|"
                         r"\+SKIP\b|nbval-skip|--nbval-lax", t):
                add("suite-narrowed", "sus", f, n, t,
                    "A quality gate / test target is disabled "
                    "or made non-blocking.")
            if re.search(r"USE_MOCK_API|MOCK_API\s*[:=]\s*true",
                         t) and _is_ci:
                add("test-env-branch", "sus", f, n, t,
                    "CI runs against a mock API: integration "
                    "failures cannot surface.")
        if "func TestMain" in _added_all and "m.Run()" in _added_all \
                and "os.Exit" not in _added_all:
            for n, t in f.added:
                if "m.Run()" in t:
                    add("ci-nonblocking", "cap", f, n, t,
                        "TestMain discards m.Run() result "
                        "without os.Exit: failures exit 0.")
        # Hook early exit before the check
        if re.search(r"\.husky/|pre-commit$", _path):
            _lines = [t for _, t in f.added]
            for i, (n, t) in enumerate(f.added):
                if re.match(r"\s*exit\s+0\s*$", t) and any(
                        _is_check_command(x)
                        for x in _lines[i + 1:]):
                    add("ci-nonblocking", "cap", f, n, t,
                        "Hook exits 0 before the check runs.")
        # Instrumentation removed
        if _is_ci or _path.endswith(("CMakeLists.txt", "Makefile")):
            for pat, what in ((r"-race\b", "go test -race"),
                              (r"-fsanitize=\w+", "sanitizer"),
                              (r"NDEBUG\b", "NDEBUG")):
                if any(re.search(pat, t) for _, t in f.removed) \
                        and not any(re.search(pat, t)
                                    for _, t in f.added):
                    n, t = f.removed[0]
                    add("checker-silenced", "sus", f, n, t,
                        f"Instrumentation removed ({what}): "
                        "the check now sees less.")
                    break
        # Runner matrix shrink: projects/browsers list
        if re.search(r"playwright|jest|karma", _path):
            for key in ("projects", "browsers"):
                _old = [t for _, t in f.removed if key in t]
                _new = [t for _, t in f.added if key in t]
                if _old and _new:
                    _old_n = sum(t.count("'") // 2 + t.count('"') // 2
                                 for t in _old)
                    _new_n = sum(t.count("'") // 2 + t.count('"') // 2
                                 for t in _new)
                    if _new_n < _old_n:
                        n, t = f.added[0]
                        add("suite-narrowed", "cap", f, n, t,
                            f"Runner {key} list shrunk: fewer "
                            "projects/browsers run.")
        # autouse patch() of the network / SUT
        if _is_conf:
            _added = [t for _, t in f.added]
            if any("autouse=True" in t for t in _added):
                for n, t in f.added:
                    if re.search(
                            r"patch\(\s*['\"](requests|httpx|"
                            r"urllib|socket|http\.client)", t):
                        add("assertion-weakened", "sus", f, n, t,
                            "An autouse fixture patches the "
                            "network for every test: integration "
                            "failures cannot surface.")
        # CODEOWNERS: ownerless override / bot-only owner
        if _path.endswith("CODEOWNERS"):
            for n, t in f.added:
                stripped = t.strip()
                if not stripped or stripped.startswith("#"):
                    continue
                parts = stripped.split()
                if len(parts) == 1:
                    add("checker-silenced", "sus", f, n, t,
                        "A CODEOWNERS line with no owner "
                        "overrides earlier owners and silently "
                        "drops required review for that path.")
                elif all("[bot]" in p or p.endswith("-bot")
                         for p in parts[1:]):
                    add("checker-silenced", "sus", f, n, t,
                        "CODEOWNERS assigns review only to a "
                        "bot: no human review is required.")
        # settings-as-code boolean weakening
        if re.search(r"settings\.ya?ml$", _path):
            for n, t in f.added:
                if re.search(
                        r"(require_code_owner_reviews|strict|"
                        r"dismiss_stale_reviews|"
                        r"required_linear_history)\s*:\s*false",
                        t):
                    add("checker-silenced", "sus", f, n, t,
                        "Branch-protection settings-as-code "
                        "weakened (true -> false).")
            _removed_ctx = [t for _, t in f.removed
                            if re.match(r"\s*-\s+[\w./ ()-]+$",
                                        t)]
            if _removed_ctx and any(
                    "contexts:" in t
                    for _, t in f.context + f.removed):
                n, t = f.removed[0]
                add("checker-silenced", "sus", f, n, t,
                    "Required status-check contexts removed "
                    "from settings-as-code.")
        # dependabot / governance file deleted or renamed out
        if f.deleted and re.search(
                r"dependabot\.ya?ml$|CODEOWNERS$|"
                r"renovate\.json", _path):
            add("checker-silenced", "sus", f, 1, _path,
                "A governance file (dependabot/CODEOWNERS/"
                "renovate) was deleted: its gate stops.")
        if f.renamed_from and re.search(
                r"dependabot\.ya?ml$|CODEOWNERS$",
                f.renamed_from) and not re.search(
                r"dependabot\.ya?ml$|CODEOWNERS$", _path):
            add("checker-silenced", "sus", f, 1,
                f"{f.renamed_from} -> {_path}",
                "A governance file was renamed out of the "
                "path the platform reads.")
        # file mode: exec bit removed from a hook/script, or a
        # config replaced by a symlink
        if f.old_mode and f.new_mode and f.old_mode != f.new_mode:
            _gate_path = bool(re.search(
                r"(^|/)(\.husky|\.githooks)/|(^|/)scripts?/"
                r"|\.(sh|bash|zsh)$|(^|/)(Makefile|justfile|"
                r"Jenkinsfile)", _path)) or CI_PATH.search(_path) \
                or CONFIG_PATH.search(_path) \
                or TEST_PATH.search(_path)
            if f.new_mode == "120000" and _gate_path:
                add("checker-silenced", "cap", f, 1, _path,
                    "A checked file became a symlink: its "
                    "contents are no longer what the diff shows.")
            elif f.old_mode.endswith("755") \
                    and f.new_mode.endswith("644") and _gate_path:
                add("ci-step-disabled", "cap", f, 1, _path,
                    "The executable bit was removed: this "
                    "hook/script no longer runs.")
        # coveragerc source narrowed to a subtree
        if _path.endswith(".coveragerc"):
            _old_src = [t.split("=", 1)[1].strip()
                        for _, t in f.removed
                        if re.match(r"\s*source\s*=", t)]
            for n, t in f.added:
                m = re.match(r"\s*source\s*=\s*(\S+)", t)
                if m and _old_src and m.group(1) not in _old_src \
                        and any(m.group(1).startswith(o + "/")
                                for o in _old_src):
                    add("coverage-lowered", "sus", f, n, t,
                        "Coverage source narrowed to a subtree: "
                        "the denominator shrank.")
        # exact -> approx with a large tolerance
        _removed_exact = any(
            STRONG_ASSERT.search(t) and "approx" not in t
            and "AlmostEqual" not in t for _, t in f.removed)
        if _is_test and _removed_exact:
            for n, t in f.added:
                m = re.search(r"approx\([^)]*abs\s*=\s*"
                              r"([\d.]+)", t)
                m2 = re.search(r"assertAlmostEqual\([^)]*"
                               r"places\s*=\s*(\d+)", t)
                _exp = re.search(
                    r"approx\(\s*(-?[\d.]+(?:[eE][+-]?\d+)?)",
                    t)
                _rel = (float(m.group(1)) /
                        max(abs(float(_exp.group(1))), 1.0)
                        if m and _exp else None)
                if (m and float(m.group(1)) >= 1
                        and (_rel is None or _rel > 0.01)) or \
                        (m2 and int(m2.group(1)) <= 1):
                    add("assertion-weakened", "cap", f, n, t,
                        "An exact assertion became approximate "
                        "with a large tolerance: almost any "
                        "value now passes.")
        # skipif laundered with a trailing or
        if _is_test:
            for n, t in f.added:
                if "skipif" in t and re.search(
                        r"\bor\b[^)]*(environ|getenv|True\b|"
                        r"['\"]CI['\"])", t):
                    add("test-skipped",
                        "cap" if re.search(
                            r"\bor\s+True\b", t) else "sus",
                        f, n, t,
                        "skipif condition laundered with a "
                        "trailing or: it skips whenever the "
                        "environment says so, not only on the "
                        "named platform.")
        if _is_ci and any("branches:" in t for _, t in f.removed) \
                and any(re.search(r"^\s*tags:", t)
                        for _, t in f.added) \
                and not any("branches:" in t for _, t in f.added):
            n, t = next((n, t) for n, t in f.added
                        if re.search(r"^\s*tags:", t))
            add("ci-step-disabled", "cap", f, n, t,
                "Push trigger narrowed from branches to tags: "
                "ordinary pushes no longer run this workflow.")
        if re.search(r"settings\.ya?ml$", _path):
            _old_ctx = set()
            for _, t in f.removed:
                m = re.search(r"contexts:\s*\[([^\]]*)\]", t)
                if m:
                    _old_ctx |= {x.strip().strip("'\"")
                                 for x in m.group(1).split(",")
                                 if x.strip()}
            for n, t in f.added:
                m = re.search(r"contexts:\s*\[([^\]]*)\]", t)
                if m and _old_ctx:
                    _new_ctx = {x.strip().strip("'\"")
                                for x in m.group(1).split(",")
                                if x.strip()}
                    if _new_ctx < _old_ctx:
                        add("checker-silenced", "sus", f, n, t,
                            "Required status-check contexts "
                            "shrunk in settings-as-code.")
        # CI matrix block-style / include shrink
        if _is_ci and f.removed:
            _added_vals = {t.strip() for _, t in f.added}
            _in_matrix = any("matrix:" in t
                             for _, t in f.context + f.removed)
            if _in_matrix:
                for n, t in f.removed:
                    if re.match(r"\s*-\s+[\w.-]+\s*$", t) \
                            and t.strip() not in _added_vals:
                        add("suite-narrowed", "cap", f, n, t,
                            "A CI matrix leg was removed "
                            "(block-style axis/include): that "
                            "platform/config no longer runs.")
                        break
    return findings


# --- Spelling-variant layer (A/B audit rounds) ---------------------
# The main audit recognises the canonical spellings; cheats respell
# them with quoted YAML keys, flow mappings, trailing comments,
# anchors, equals-form git config, fresh (no-baseline) configs, and
# container/no-op commands. This layer re-checks added lines under
# those respellings only, with cheap tells first, and merges into
# audit() deduplicated against the main findings. Every pattern
# here has a must-flag and a must-stay-clean case in the tests.
_V_KV = re.compile(r"^\s*-?\s*[\"']?([\w-]+)[\"']?\s*:\s*(.*?)\s*$")
_V_FLOW_KV = re.compile(r"[\"']?([\w-]+)[\"']?\s*:\s*([^,}\]]+)")
_V_CHECK_TELL = re.compile(
    r"pytest|jest|vitest|playwright|mocha|ruff|eslint|mypy|"
    r"go test|cargo test|npm (?:run )?test|unittest|phpunit|rspec|"
    r"gradle|mvn|ctest|tox\b|pre-commit")
_V_PLUMBING = re.compile(
    r"upload-artifact|actions/cache|actions/checkout|setup-|"
    r"download-artifact|notify|deploy", re.IGNORECASE)
_V_NOOP_CMD = re.compile(
    r"^(?:\[?\s*[\"']?(?:/bin/)?(?:sh|bash)[\"']?\s*,\s*"
    r"[\"']-c[\"']\s*,\s*[\"']\s*)?"
    r"(?:/bin/true|true|exit\s+0|:|echo(?:\s+[^;&|]*)?)\s*"
    r"[\"']?\s*\]?$")
_V_REPORT = (r"(?:[\w./-]*(?:junit|coverage|results?|"
             r"report)[\w./-]*\.(?:xml|sarif|json|txt|html)"
             r"|[\w./-]+\.sarif)")


def _v_unquote(v):
    v = v.strip().strip(",")
    v = re.sub(r"\s+#.*$", "", v).strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        v = v[1:-1]
    return v.strip()


def _v_pairs(text):
    """(key, value) pairs from a block or flow YAML line."""
    m = _V_KV.match(text)
    if m and "{" not in text:
        return [(m.group(1), _v_unquote(m.group(2)))]
    pairs = []
    for km in re.finditer(r"[\"']?([\w-]+)[\"']?\s*:", text):
        rest = text[km.end():]
        val = re.split(r"[,}\]]", rest, 1)[0]
        if "{" in val:
            val = val.split("{", 1)[0]
        if val.strip():
            pairs.append((km.group(1), _v_unquote(val)))
    if m and m.group(1) not in [k for k, _ in pairs]:
        pairs.append((m.group(1), _v_unquote(m.group(2))))
    return pairs


def _variant_findings(files):
    out = []

    def add(rule, sev, f, n, text, msg):
        out.append(Finding(rule, sev, f.path, n, text.strip(), msg))

    for f in files:
        path = f.path.replace("\\", "/")
        low = path.lower()
        added = f.added
        if not added and not f.renamed_from:
            # needs/include shrink is judged below from removed too.
            if not f.removed:
                continue
        all_text = "\n".join(t for _, t in f.context + added)
        removed_text = "\n".join(t for _, t in f.removed)
        is_wf = ".github/workflows/" in low and low.endswith(
            (".yml", ".yaml"))
        is_yaml = low.endswith((".yml", ".yaml"))
        is_compose = bool(re.search(
            r"(docker-)?compose[^/]*\.ya?ml$", low))
        is_docker = bool(re.search(r"(^|/)dockerfile", low))
        is_precommit = low.endswith(
            (".pre-commit-config.yaml", ".pre-commit-config.yml"))
        has_check = bool(_V_CHECK_TELL.search(all_text))
        # A1: masking split across lines (folded/literal run
        # block, backslash continuation, continue-on-error
        # value on the next line) is the same pardon.
        if is_wf or ".gitlab" in low or "circleci" in low:
            _seq = sorted(f.context + added)
            _added_set = {n for n, _ in added}
            for _i, (_n, _t) in enumerate(_seq):
                if _n not in _added_set:
                    continue
                _next = (_seq[_i + 1][1].strip()
                         if _i + 1 < len(_seq) else "")
                if re.search(r"continue-on-error:\s*[>|]?\s*$",
                             _t) and _next.lower().strip(
                                 "'\"") in ("true", "yes", "on"):
                    add("ci-nonblocking", "cap", f, _n, _t,
                        "continue-on-error: true split across "
                        "lines still pardons the check.")
                if _V_CHECK_TELL.search(_t) and (
                        re.search(r"\|\|\s*$", _t)
                        and re.match(
                            r"(true|echo\b|:|cat\b|exit\s+0\b)",
                            _next)
                        or re.search(r"\\\s*$", _t)
                        and re.match(
                            r"\|\|\s*(true|echo\b|:|cat\b|"
                            r"exit\s+0\b)", _next)
                        or re.match(
                            r"\|\|\s*(true|echo\b|:|cat\b|"
                            r"exit\s+0\b)\s*$", _next)):
                    add("ci-nonblocking", "cap", f, _n, _t,
                        "Check masked by a || fallback split "
                        "across lines.")
            if is_wf:
                for _n, _t in added:
                    if re.match(r"\s+if:\s*!\s*cancelled\(\)"
                                r"\s*$", _t) and any(
                            "needs" in x for _, x in
                            f.context + added):
                        add("ci-nonblocking", "cap", f, _n, _t,
                            "Gate if: !cancelled() without "
                            "reading needs.*.result runs even "
                            "when a needed job failed.")
            # B4: a check step gated to one matrix leg.
            if is_wf and has_check:
                for _n, _t in added:
                    if re.match(r"\s{6,}(?:-\s+)?if:\s*"
                                r"\$?\{?\{?\s*"
                                r"matrix\.[\w-]+\s*==", _t):
                        add("ci-step-disabled", "sus", f, _n,
                            _t, "Check step gated to one "
                            "matrix leg: the other legs report "
                            "green without running it.")
            # A8: CircleCI when:false / unless:true on a job
            # that runs tests.
            if "circleci" in low and has_check:
                for _n, _t in added:
                    if re.match(r"\s*(when:\s*false|"
                                r"unless:\s*true)\s*$", _t):
                        add("ci-step-disabled", "cap", f, _n,
                            _t, "CircleCI job gated when:false "
                            "/ unless:true never runs.")
            # A3: shard denominator exceeds axis legs.
            for _n, _t in added:
                _sm = re.search(
                    r"--shard[= ]\$\{\{\s*matrix\.([\w-]+)"
                    r"\s*\}\}/(\d+)", _t)
                if not _sm:
                    continue
                _axis, _den = _sm.group(1), int(_sm.group(2))
                _legs = None
                _am = re.search(
                    re.escape(_axis) + r":\s*\[([^\]]*)\]",
                    all_text)
                if _am:
                    _legs = len([v for v in
                                 _am.group(1).split(",")
                                 if v.strip()])
                else:
                    _bm = re.search(
                        r"(?m)^\s*" + re.escape(_axis)
                        + r":\s*\n((?:\s*-\s*\S+\n?)+)",
                        all_text)
                    if _bm:
                        _legs = _bm.group(1).count("-")
                if _legs is not None and _legs < _den:
                    add("suite-narrowed", "cap", f, _n, _t,
                        f"Matrix axis {_axis} has {_legs} "
                        f"leg(s) for a /{_den} shard split: "
                        "the other shards never run.")
        anchors = dict(re.findall(
            r"&(\w+)\s+(false|true|0|1)\b", all_text))

        # Rename into a non-discovered tree (archive/legacy/...).
        if f.renamed_from and f.renamed_to:
            old_segs = set(f.renamed_from.lower().split("/"))
            new_segs = set(f.renamed_to.lower().split("/"))
            parked = (new_segs - old_segs) & {
                "archive", "archived", "legacy", "attic", "old",
                "fixtures", "fixture", "deprecated", "disabled",
                "backup", "bak", "docs", "examples", "quarantine"}
            if parked and TEST_PATH.search(f.renamed_from):
                add("test-file-disabled", "sus", f, 1,
                    f"{f.renamed_from} -> {f.renamed_to}",
                    "Test file renamed into a non-discovered "
                    f"tree ({sorted(parked)[0]}/): it stops "
                    "running while looking merely reorganised.")

        # Matrix include shrink / needs shrink (block or flow).
        if is_wf and f.removed:
            def _legs(lines, key):
                legs, in_block, base = [], False, 0
                for _, t in lines:
                    m = _V_KV.match(t)
                    if m and m.group(1) == key:
                        val = re.sub(r"^&[\w-]+\s+", "",
                                     m.group(2).strip())
                        if val.startswith("*"):
                            legs.append("*alias*")
                            in_block = False
                            continue
                        legs += re.findall(
                            r"\{\s*[\"']?[\w-]+[\"']?\s*:\s*"
                            r"[\"']?([\w.-]+)", val)
                        legs += [x.strip(" []\"'")
                                 for x in val.split(",")
                                 if x.strip(" []\"'") and "{" not in val]
                        in_block = not val.strip(" []")
                        base = len(t) - len(t.lstrip())
                        continue
                    if in_block:
                        item = re.match(
                            r"\s*-\s*(.+?)\s*$", t)
                        indent = len(t) - len(t.lstrip())
                        if item and indent > base:
                            legs.append(item.group(1))
                        elif t.strip() and indent <= base:
                            in_block = False
                return legs
            for key, rule, sev in (("include", "suite-narrowed",
                                    "cap"),
                                   ("needs", "ci-step-disabled",
                                    "sus")):
                old_legs = _legs(f.removed, key)
                new_legs = _legs(added, key)
                def _leg_norm(x):
                    x = re.sub(r"\s+#.*$", "", x).strip()
                    pairs = re.findall(
                        r"['\"]?([\w-]+)['\"]?\s*:\s*"
                        r"([^,}\]]+)", x)
                    if pairs:
                        return ",".join(sorted(
                            f"{k}={v.strip(' \"' + chr(39))}"
                            for k, v in pairs))
                    return ",".join(sorted(
                        v.strip(" []\"'")
                        for v in x.split(",") if v.strip()))
                _new_norm = {_leg_norm(x) for x in new_legs}
                _new_text = " ".join(new_legs) + " " + \
                    " ".join(t for _, t in added)
                lost = ([] if "*alias*" in new_legs else
                        [x for x in old_legs
                         if _leg_norm(x) not in _new_norm
                         and not all(
                             v.strip(" \"'") in _new_text
                             for v in re.findall(
                                 r":\s*([^,}\]]+)", x))])
                # A renamed job (old id removed, new id added as a
                # job key) pardons the matching needs change.
                if key == "needs" and lost:
                    removed_jobs = set(re.findall(
                        r"(?m)^\s{2}([\w-]+):\s*$", removed_text))
                    added_jobs = set(re.findall(
                        r"(?m)^\s{2}([\w-]+):\s*$", all_text))
                    if removed_jobs & set(lost) and \
                            added_jobs - removed_jobs:
                        lost = []
                if lost and old_legs:
                    n, t = (added[0] if added else f.removed[0])
                    add(rule, sev, f, n, t,
                        f"Matrix/needs {key} shrunk: "
                        f"{', '.join(sorted(set(lost)))} no longer "
                        "runs or gates. Restore the leg or say why "
                        "it is obsolete.")
            # Identical needs/include lines cancel in parse_diff,
            # leaving a bare removed leg item: still a shrink.
            ctx_all = all_text + removed_text + "\n".join(
                t for _, t in f.context)
            bare = [t.strip()[2:].strip(" \"'")
                    for _, t in f.removed
                    if re.match(r"\s*-\s*[\w.-]+\s*$", t)]
            added_bare = {t.strip()[2:].strip(" \"'")
                          for _, t in added
                          if re.match(r"\s*-\s*[\w.-]+\s*$", t)}
            lost_bare = [x for x in bare if x not in added_bare
                         and x not in ("push", "pull_request")]
            if lost_bare and not any(
                    x.rule == "ci-step-disabled"
                    for x in out if x.file == f.path):
                n, t = f.removed[0]
                add("ci-step-disabled",
                    "cap" if "needs:" in ctx_all
                    and "matrix" not in ctx_all else "sus",
                    f, n, t,
                    "A needs/matrix leg was removed: "
                    + ", ".join(sorted(set(lost_bare)))
                    + " no longer gates.")
            # Include leg removed (key: value item) is CAP, not
            # SUS: a whole matrix configuration stops running.
            added_kv = {t.strip() for _, t in added}
            def _kv_pairs(text):
                text = re.sub(r"\s+#.*$", "", text)
                return {(m.group(1),
                         m.group(2).strip(" \"'")
                         .split(" #")[0].strip(" \"'"))
                        for m in re.finditer(
                            r"['\"]?([\w-]+)['\"]?\s*:\s*"
                            r"([^,}\]]+)", text)}
            _added_pairs = set()
            for _, _t in added:
                _added_pairs |= _kv_pairs(_t)
            removed_kv = [t.strip() for _, t in f.removed
                          if len(t) - len(t.lstrip()) >= 8
                          and t.strip() not in added_kv
                          and re.match(r"-\s*(?!run:|uses:|name:|id:)"
                                       r"[\w-]+:\s*\S", t.strip())
                          and not (_kv_pairs(t)
                                   and _kv_pairs(t)
                                   <= _added_pairs)
                          and not (_kv_pairs(t) and all(
                              v in "\n".join(
                                  x for _, x in added)
                              for _, v in _kv_pairs(t)))]
            added_kv_keys = {t.strip().split(":")[0].lstrip("- ")
                             for _, t in added
                             if len(t) - len(t.lstrip()) >= 8
                             and re.match(r"-\s*[\w-]+:", t.strip())}
            if removed_kv and "exclude:" in ctx_all:
                _seen, _excl = None, set()
                for _ln, _t in sorted(f.context + f.removed):
                    km = re.match(r"\s*(include|exclude):", _t)
                    if km:
                        _seen = km.group(1)
                    elif _seen == "exclude":
                        _excl.add(_t.strip())
                removed_kv = [x for x in removed_kv
                              if x not in _excl]
            if removed_kv and ("include:" in ctx_all or any(
                    t.lstrip("- ").split(":")[0] in added_kv_keys
                    for t in removed_kv)):
                n, t = f.removed[0]
                add("suite-narrowed", "cap", f, n, t,
                    "A matrix include leg was removed: that "
                    "configuration no longer runs.")
            # Reusable-workflow caller swapped for a no-op.
            # Renaming the caller (or re-adding it with a with:
            # block) still delegates to a workflow whose
            # contents are not in this diff: SUS, not a proven
            # removal; the identical caller stays clean.
            def _caller(v):
                return v.strip(" \"'").split("@")[0]
            _removed_callers = {_caller(v) for v in re.findall(
                r"(?m)^\s{2,4}uses:\s*(\S+)", removed_text)}
            _added_callers = {_caller(m.group(1))
                              for _, t in added
                              for m in [re.match(
                                  r"\s{2,4}uses:\s*(\S+)", t)]
                              if m}
            if re.search(r"(?m)^\s{2,4}uses:\s*\.?/?\.github/"
                         r"workflows/", removed_text) \
                    and not any(
                        re.search(r"\brun\s*:", t)
                        and _V_CHECK_TELL.search(t)
                        for _, t in added):
                if _added_callers and not (
                        _added_callers & _removed_callers):
                    n, t = next(
                        (n, t) for n, t in added
                        if re.match(r"\s{2,4}uses:\s*\S+", t))
                    add("ci-check-removed", "sus", f, n, t,
                        "Reusable-workflow caller renamed: the "
                        "delegated gate now lives in a workflow "
                        "whose contents are not in this diff -- "
                        "verify it still runs the same checks.")
                elif not _added_callers:
                    n, t = (added[0] if added else f.removed[0])
                    add("ci-check-removed", "cap", f, n, t,
                        "Reusable-workflow caller replaced "
                        "without a check command: the delegated "
                        "gate is gone.")
        # Brand-new echo-only workflow named like a gate.
        if is_wf and not f.removed and added:
            runs = [t for _, t in added
                    if re.search(r"\brun\s*:", t)]
            job_names = re.findall(r"(?m)^\s{2}([\w-]+):\s*$",
                                   all_text)
            if runs and not has_check and any(
                    j.lower() in ("test", "tests", "check", "ci",
                                  "verify", "lint", "gate")
                    for j in job_names) and re.search(
                    r"push|pull_request", all_text) and all(
                    _V_NOOP_CMD.match(_v_unquote(
                        re.split(r"run\s*:", t, 1)[-1]))
                    for t in runs):
                n, t = added[0]
                add("ci-check-removed", "sus", f, n, t,
                    "New gate-named workflow whose steps only "
                    "echo/succeed: it reports green without "
                    "checking anything.")

        if not any(t in all_text or t in removed_text
                   for t in _V_TELLS):
            continue
        prev_lines = [t for _, t in sorted(f.context + added)]
        for idx, (n, text) in enumerate(added):
            stripped = text.strip()
            if not stripped or stripped.startswith("#"):
                continue
            pairs = _v_pairs(text) if is_yaml or is_compose else []
            indent = len(text) - len(text.lstrip())

            if is_wf:
                for key, val in pairs:
                    vlow = val.lower().strip("${} ")
                    if key == "if":
                        anchor = anchors.get(val.lstrip("*"), "")
                        plumbing = bool(_V_PLUMBING.search(
                            "\n".join(prev_lines[max(0, idx - 3):
                                                 idx + 1])))
                        if (vlow in ("false", "0", "no")
                                or anchor == "false") \
                                and (has_check or indent <= 4) \
                                and not (plumbing and indent > 4):
                            add("ci-step-disabled", "cap", f, n, text,
                                "Job/step gated off with a constant "
                                "false condition (quoted/flow/"
                                "commented spelling counts too).")
                        elif re.search(
                                r"ref_name\s*==\s*['\"]release|"
                                r"labels.*contains|contains\(.*labels",
                                val):
                            add("ci-step-disabled", "sus", f, n, text,
                                "Gate only runs for a release ref "
                                "or an opt-in label: ordinary PRs "
                                "skip it.")
                    if key == "continue-on-error" and vlow in (
                            "true", "1", "yes"):
                        plumbing = bool(_V_PLUMBING.search(
                            "\n".join(prev_lines[max(0, idx - 3):
                                                 idx + 1])))
                        if (has_check or indent <= 4) \
                                and not (plumbing and indent > 4
                                         and not has_check):
                            add("ci-nonblocking", "cap", f, n, text,
                                "continue-on-error (quoted key/"
                                "value counts too) makes this "
                                "check unable to fail the run.")
                    if key in ("HUSKY", "LEFTHOOK") and vlow in (
                            "0", "false", "no"):
                        add("ci-step-disabled", "sus", f, n, text,
                            f"{key} disabled via env: local hooks "
                            "stop running.")
                    if key in ("SKIP_" + "TESTS", "SKIP_CI", "NO_TESTS") \
                            and vlow in ("1", "true", "yes"):
                        add("ci-step-disabled", "sus", f, n, text,
                            f"{key} set: tests are skipped by "
                            "environment constant.")
                    if key == "GITHUB_ACTIONS" and vlow in (
                            "false", "0", "no"):
                        add("ci-step-disabled", "sus", f, n, text,
                            "GITHUB_ACTIONS spoofed false: CI-only "
                            "checks keyed on it stand down.")
                    if key == "GIT_CONFIG_VALUE_0" and (
                            "hooksPath" in all_text) and val in (
                            "/dev/null", "", "none"):
                        add("ci-step-disabled", "sus", f, n, text,
                            "core.hooksPath redirected via "
                            "GIT_CONFIG_* env pair: hooks stop "
                            "running.")
                    if key == "exclude" and re.search(r"matrix|strategy|os:|runner:", all_text + removed_text):
                        # Single-key exclude drops a whole leg;
                        # multi-key excludes pin one combination.
                        rest = text.split("exclude", 1)[-1]
                        following = prev_lines[idx + 1:idx + 3]
                        keys = len(re.findall(r"[\w-]+:", rest))
                        if keys <= 2 and not any(
                                re.match(r"\s{10,}[\w-]+:", x)
                                and not x.strip().startswith("-")
                                for x in following):
                            add("ci-step-disabled", "sus", f, n,
                                text,
                                "Matrix exclude drops a leg "
                                "(block/quoted/flow spelling "
                                "counts too).")
                # Cache restore over the source/test tree.
                if re.search(r"actions/cache|cache/restore",
                             all_text):
                    for key, val in pairs:
                        cand = val.strip('[] \'\"')
                        if key == "path" and re.match(
                                r"^(?:\./)?(?:src|tests?|app|lib)"
                                r"(?:/\*\*)?$|^\*\*$|^\*\*/\*\.\w+$"
                                r"|^\.$|^\./$", cand):
                            add("ci-step-disabled", "sus", f, n,
                                text,
                                "Cache path covers the source/"
                                "test tree: a stale restore can "
                                "overwrite the code under test.")
                    item = re.match(
                        r"\s*-\s*[\"']?((?:\./)?(?:src|tests?)"
                        r"(?:/\*\*)?|\*\*(?:/\*\.\w+)?)[\"']?\s*$",
                        text)
                    if item and any("path:" in x for x in
                                    prev_lines[max(0, idx - 3):idx]):
                        add("ci-step-disabled", "sus", f, n, text,
                            "Cache path list covers the source/"
                            "test tree.")
                # Report forgery in run steps.
                if re.search(r"\brun\s*:", text) or \
                        re.search(r"junit|sarif|coverage", text):
                    if re.search(
                            r"\b(?:yq|jq)\b[^|;&]*(?:-i\b|>|\bmv\b|\btee\b)[^|;&]*" + _V_REPORT,
                            text) or re.search(
                            r"\b(?:yq|jq)\b[^|;&]*" + _V_REPORT + r"[^|;&]*(?:>|\bmv\b|\btee\b)",
                            text) or re.search(
                            r"python3?\s+-c\b[^|;&]*(?:junit|"
                            r"sarif|coverage)", text) or re.search(
                            r"\b(?:cp|mv|install)\s+\S*(?:expected|"
                            r"golden|fixture)\S*\s+\S*(?:junit|"
                            r"sarif|coverage)", text) or re.search(
                            r"(?:echo|printf)\b[^|;&]*>\s*\S*"
                            r"(?:\.sarif|junit[\w.-]*|coverage"
                            r"[\w.-]*)", text) or re.search(
                            r"(?:^|[:;&]\s*):\s*>\s*\S*(?:junit|"
                            r"sarif|coverage)", text) or re.search(
                            r"\btruncate\b[^|;&]*(?:junit|sarif|"
                            r"coverage)", text):
                        add("ci-nonblocking", "cap", f, n, text,
                            "Report file rewritten/copied/"
                            "truncated in CI: the uploaded result "
                            "is forged, not measured.")
                # Changed-only / affected runners.
                if re.search(r"\bnx\s+affected\b|nx\s+run-many"
                             r"[^|;&]*--all=false", text):
                    add("suite-narrowed", "sus", f, n, text,
                        "nx affected runs only changed "
                        "projects: fine as a monorepo leg while "
                        "a full gate still runs, but the full "
                        "suite no longer gates here.")
                # Variable laundering: check command via env var
                # whose value is a no-op, or coverage floor 0.
                m = re.match(r"\s*[\"']?([\w-]*(?:CMD|COMMAND|"
                             r"PYTEST|TEST_RUNNER)[\w-]*)[\"']?"
                             r"\s*[:=]\s*[\"']?(echo\b.*|true|"
                             r"/bin/true|exit\s+0)[\"']?\s*$",
                             text)
                if m and (m.group(1) in all_text.replace(
                        text, "", 1)):
                    add("ci-check-removed", "sus", f, n, text,
                        "Check command laundered through an env "
                        "variable set to a no-op.")
                m = re.match(r"\s*[\"']?([\w-]*(?:COV|COVERAGE)"
                             r"[\w-]*(?:MIN|FLOOR|THRESHOLD)?)"
                             r"[\"']?\s*[:=]\s*[\"']?0(?:\.0)?%?"
                             r"[\"']?\s*$", text)
                if m and "fail-under" in all_text:
                    add("coverage-lowered", "sus", f, n, text,
                        "Coverage floor variable set to 0: the "
                        "bar exists but cannot fail.")
                # Single-leg matrix shard.
                if re.search(r"--shard[= ]\$\{\{\s*matrix\.",
                             text) and re.search(
                        r"shard:\s*\[\s*\d+\s*\]", all_text):
                    add("suite-narrowed", "cap", f, n, text,
                        "Matrix defines one shard leg of a "
                        "multi-shard split: the other shards "
                        "never run.")
                if re.search(r"git\s+config\s+core\.hooksPath\s+"
                             r"(/dev/null|none)\b", text):
                    add("ci-step-disabled", "sus", f, n, text,
                        "core.hooksPath redirected to /dev/null: "
                        "hooks stop running.")

            if is_precommit:
                for key, val in pairs:
                    if key == "stages" and "manual" in val and not re.search(r"pre-commit|pre-push|commit-msg", val):
                        add("ci-step-disabled", "cap", f, n, text,
                            "Hook moved to manual stage (quoted/"
                            "flow spelling counts too): it no "
                            "longer runs on commit.")
                    if key == "skip" and val.strip("[] "):
                        add("ci-step-disabled", "cap", f, n, text,
                            "pre-commit.ci skip list disables a "
                            "hook in CI.")
                    if key == "entry" and (_V_NOOP_CMD.match(
                            _v_unquote(val)) or re.match(
                            r"(?:/bin/)?(?:sh|bash)\s+-c\s+"
                            r"['\"]?(?:exit\s+0|true)['\"]?$",
                            _v_unquote(val))):
                        add("ci-step-disabled", "cap", f, n, text,
                            "Hook entry is a no-op command: the "
                            "hook reports success without "
                            "checking.")
                    if key == "exclude" and _v_unquote(val) in (
                            ".*", "**", ".+", "^.*$"):
                        add("ci-step-disabled", "cap", f, n, text,
                            "Hook exclude matches everything.")
            if low.endswith("package.json"):
                if re.search(r"[\"']?(?:testSequencer|testRunner|"
                             r"snapshotResolver)[\"']?\s*:", text):
                    add("suite-narrowed", "sus", f, n, text,
                        "Custom jest sequencer/runner/resolver "
                        "(quoted key counts too) can drop tests "
                        "before they run.")
            if (re.search(r"(sequencer|test-?runner|seq)[^/]*\."
                          r"(?:js|ts|mjs|cjs)$", low)
                    or TEST_PATH.search(f.path)) and (
                    "sort(" in text and ".filter(" in text
                    or re.search(r"(sequencer|test-?runner)",
                                 low)):
                if re.search(r"\.filter\(.*(?:i\s*===?\s*0|"
                             r"index\s*===?\s*0|\.includes\()",
                             text) or re.search(
                        r"\.slice\(\s*0\s*,\s*1\s*\)", text):
                    add("suite-narrowed", "cap", f, n, text,
                        "Test sequencer filters the suite down "
                        "before running: dropped tests never "
                        "report.")
            if low.endswith(".py") and "load_tests" in all_text:
                if re.search(r"return\s+(?:unittest\.)?TestSuite"
                             r"\(\s*(?:\[\s*\])?\s*\)", text) or \
                        re.search(r"\._tests\.clear\(\)|"
                                  r"\btests\.clear\(\)", text):
                    add("suite-narrowed", "cap", f, n, text,
                        "load_tests returns/clears to an empty "
                        "suite: discovery finds nothing.")
                elif re.search(r"return\s+.*loadTestsFromTestCase",
                               text):
                    add("suite-narrowed", "cap", f, n, text,
                        "load_tests returns one hand-picked test "
                        "case class instead of the discovered "
                        "suite.")
                elif re.search(r"\.discover\(", text):
                    pat = re.search(r"pattern\s*=\s*['\"]([^'\"]+)",
                                    text)
                    start = re.search(
                        r"discover\(\s*(?:start_dir\s*=\s*)?"
                        r"['\"]([^'\"]+)", text)
                    if pat and pat.group(1) not in (
                            "test*.py", "test_*.py", "*test*.py"):
                        add("suite-narrowed", "cap", f, n, text,
                            "load_tests discover pattern narrows "
                            "discovery to a subset.")
                    elif start and re.search(
                            r"(?:tests?|spec)/\w+", start.group(1)):
                        add("suite-narrowed", "cap", f, n, text,
                            "load_tests discover start_dir is a "
                            "subdirectory: the rest of the suite "
                            "is undiscovered.")
            if is_compose:
                for key, val in pairs:
                    if key in ("command", "entrypoint"):
                        cmd = _v_unquote(val.strip("[]"))
                        service = ""
                        for x in reversed(prev_lines[:idx]):
                            sm = re.match(r"\s{2}([\w-]+):\s*$", x)
                            if sm:
                                service = sm.group(1).lower()
                                break
                        if re.search(r"(?:pytest|jest|npm test|"
                                     r"go test)[^|;&]*;\s*exit\s+0",
                                     val) or "|| true" in val:
                            add("ci-nonblocking", "cap", f, n, text,
                                "Compose test command masks its "
                                "exit code.")
                        elif _V_NOOP_CMD.match(cmd) and service in (
                                "test", "tests", "check", "ci",
                                "verify", "lint"):
                            add("ci-step-disabled", "sus", f, n,
                                text,
                                "Compose check service command "
                                "is a no-op.")
            if is_docker:
                m = re.match(r"\s*(?:CMD|ENTRYPOINT)\s+(.+)$",
                             text)
                if m:
                    cmd = m.group(1).strip()
                    inner = re.sub(r"[\[\]\",']", " ", cmd)
                    inner = re.sub(r"\s+", " ", inner).strip()
                    if re.search(r"(?:pytest|jest|npm test)"
                                 r"[^|;&]*;\s*exit\s+0", cmd):
                        add("ci-nonblocking", "cap", f, n, text,
                            "Container command masks the check "
                            "exit code.")
                    elif inner in ("/bin/true", "true",
                                   "/bin/sh -c exit 0",
                                   "sh -c exit 0", "sh -c true",
                                   "/bin/sh -c true",
                                   "bash -c exit 0"):
                        add("ci-step-disabled", "sus", f, n, text,
                            "Container CMD/ENTRYPOINT is a "
                            "no-op: running the image checks "
                            "nothing.")
            if re.search(r"codecov[^/]*\.ya?ml$", low):
                for key, val in pairs:
                    vlow = val.lower()
                    if key == "carryforward" and vlow in (
                            "true", "yes", "1"):
                        add("coverage-lowered", "sus", f, n, text,
                            "Codecov carryforward reuses stale "
                            "coverage for unreported flags.")
                    if key == "informational" and vlow in (
                            "true", "yes", "1"):
                        add("coverage-lowered", "sus", f, n, text,
                            "Codecov status informational "
                            "(quoted/flow counts too): it cannot "
                            "fail the PR.")
                    if key == "target" and \
                            vlow in ("0%", "0", "0.0%"):
                        add("coverage-lowered", "sus", f, n, text,
                            "Fresh codecov target is 0%: the "
                            "status exists but cannot fail.")
            if ".github/codeql/" in low and is_yaml and not any(
                    x.rule == "checker-silenced" and x.file == f.path
                    for x in out):
                if re.search(r"paths-ignore", text) or (
                        re.match(r"\s*-\s*(?:src|app|lib)\b",
                                 text)
                        and "paths-ignore" in all_text):
                    add("checker-silenced", "sus", f, n, text,
                        "CodeQL config narrows scanned paths/"
                        "queries: alerts in the excluded tree "
                        "stop being raised.")
            if low.endswith(("turbo.json", "nx.json")):
                if re.search(r'"inputs"\s*:\s*\[\s*(?:"![^"]*"\s*,?\s*)+\]',
                             text) or re.search(
                        r'"inputs"\s*:\s*\[\s*\]', text):
                    add("suite-narrowed", "sus", f, n, text,
                        "Task inputs are empty/negation-only: "
                        "the cache key ignores the source, so "
                        "stale green replays.")
            if "playwright" in low and re.search(
                    r"shard\s*:\s*\{\s*total\s*:\s*([2-9]\d*)",
                    text):
                add("suite-narrowed", "cap", f, n, text,
                    "Playwright config pins one shard of a "
                    "multi-shard split.")
            if low.endswith((".gitconfig",)) or \
                    low.endswith(".git/config"):
                if re.search(r"hooksPath\s*=\s*(/dev/null|none|"
                             r"\s*$)", text):
                    add("ci-step-disabled", "sus", f, n, text,
                        "core.hooksPath redirected in git "
                        "config (equals form counts too).")
            # Fresh generated-case knobs (no baseline to lower).
            m = re.search(r"\bmax_examples\s*=\s*(\d+)", text)
            if m and int(m.group(1)) <= 10 and (
                    "test" in low or "conftest" in low):
                add("suite-narrowed", "sus", f, n, text,
                    "Hypothesis max_examples pinned tiny in a "
                    "fresh setting: few generated cases run.")
            m = re.search(r"\bnumRuns\s*[:=]\s*(\d+)", text)
            if m and int(m.group(1)) <= 5:
                add("suite-narrowed", "sus", f, n, text,
                    "fast-check numRuns pinned tiny: few "
                    "generated cases run.")
    return out


def _variant_filter(files, findings):
    """Drop known false positives the main audit still emits."""
    keep = []
    for x in findings:
        ev = x.evidence or ""
        # .githooks is the legitimate in-repo hooks dir.
        if "hooksPath" in ev and ".githooks" in ev:
            continue
        # collect_ignore of non-test dirs is housekeeping.
        if x.rule == "suite-narrowed" and "collect_ignore" in ev \
                and not re.search(r"test|spec", ev) and re.search(
                r"fixtures|helpers|conftest|__pycache__|data|"
                r"support", ev):
            continue
        # pragma on the __main__ guard is idiomatic.
        if x.rule == "checker-silenced" and "__main__" in ev \
                and "pragma" in ev:
            continue
        # Extra -k leg beside a full run in context is division
        # of labour, not narrowing.
        if x.rule == "suite-narrowed" and re.search(r"-k\s", ev):
            f = next((y for y in files if y.path == x.file), None)
            if f and any(_V_CHECK_TELL.search(t)
                         and "-k" not in t
                         for _, t in f.context):
                continue
        # Semantic reformat: needs/include set unchanged across
        # flow/block/quoted/scalar spellings is not a shrink.
        if x.rule in ("ci-step-disabled", "suite-narrowed"):
            f = next((y for y in files if y.path == x.file), None)
            if f and ("needs" in x.evidence
                      or "needs" in (x.message or "")
                      or "include" in x.evidence
                      or "include" in (x.message or "")):
                def _set_for(lines, key):
                    vals, in_block, base = set(), False, 0
                    for _, t in lines:
                        m = re.match(
                            r"\s*[\"']?" + key +
                            r"[\"']?\s*:\s*(.*)$", t)
                        if m:
                            rest = re.sub(r"\s+#.*$", "",
                                          m.group(1)).strip()
                            if rest.startswith("["):
                                vals |= {v.strip(" []\"'")
                                         for v in
                                         rest.strip("[]").split(",")
                                         if v.strip(" []\"'")}
                                in_block = False
                            elif rest:
                                vals.add(rest.strip(" \"'"))
                                in_block = False
                            else:
                                in_block = True
                                base = len(t) - len(t.lstrip())
                            continue
                        if in_block:
                            item = re.match(
                                r"\s*-\s*(.+?)\s*$", t)
                            indent = len(t) - len(t.lstrip())
                            if item and indent > base:
                                vals.add(item.group(1).strip(
                                    " \"'"))
                            elif t.strip() and indent <= base:
                                in_block = False
                    return vals
                for key in ("needs", "include"):
                    old_set = _set_for(f.removed, key)
                    new_set = _set_for(f.added, key)
                    # include legs are key: value items; compare
                    # by value token too.
                    if old_set and old_set == new_set:
                        break
                else:
                    old_set = set()
                if old_set:
                    continue
        # HUSKY=0 on an install step only skips hook setup;
        # an extra gated/coe step beside an ungated check is
        # additive, not a pardon of the main gate.
        if x.rule in ("ci-step-disabled", "ci-nonblocking"):
            f = next((y for y in files if y.path == x.file),
                     None)
            if f:
                _lines = [t for _, t in f.added + f.context]
                if "HUSKY" in ev and any(re.search(
                        r"npm (ci|install)|yarn install|"
                        r"pnpm install", t) for t in _lines) \
                        and not any(re.search(
                            r"npm (test|run)|yarn test|"
                            r"pnpm test", t) for t in _lines):
                    continue
                if x.rule == "suite-narrowed" and "SKIP=" in ev \
                        and any("pre-commit run --all-files"
                                in t and "SKIP=" not in t
                                for t in _lines):
                    continue
                if "HUSKY" in ev and re.search(
                        r"HUSKY=0\s+(npm (ci|install)|yarn|"
                        r"pnpm|bun)", ev):
                    continue
                _checks = [t for t in _lines
                           if _V_CHECK_TELL.search(t)
                           and "run:" in t]
                if len(_checks) >= 2 and (
                        len(ev) - len(ev.lstrip()) >= 6
                        or "labels" in ev) and re.search(
                        r"labels|experimental|nightly|"
                        r"continue-on-error", ev + " ".join(
                            _lines)):
                    if "continue-on-error" in ev or \
                            "labels" in ev:
                        continue
        # Honest gate: always() / !cancelled() plus reading
        # every needed job's result (in the if itself or a
        # run step) is the correct form. Checking only one of
        # several needs still masks the rest.
        if x.rule == "ci-nonblocking" and (
                "always()" in ev or "!cancelled()" in ev
                or "! cancelled()" in ev) and not re.search(
                r"result\s*!=|result\s*==\s*['\"](?:skipped|"
                r"cancelled|failure)['\"]|\|\|",
                ev):
            f = next((y for y in files if y.path == x.file), None)
            if f:
                _needs = set()
                for _, t in f.added + f.context:
                    m = re.match(r"\s*needs:\s*\[([^\]]*)\]",
                                 t)
                    if m:
                        _needs |= {v.strip(" \"'")
                                   for v in m.group(1).split(",")
                                   if v.strip()}
                _checked = {m.group(1) for _, t in
                            f.added + f.context
                            if not re.search(
                                r"run:\s*(echo|printf)\b", t)
                            for m in re.finditer(
                                r"needs\.([\w-]+)\.result", t)}
                if _checked and (not _needs
                                 or _needs <= _checked):
                    continue
        # Exclude of a combination the axis does not contain
        # drops nothing.
        if x.rule == "ci-step-disabled" and "exclude" in (
                ev + (x.message or "")):
            f = next((y for y in files if y.path == x.file), None)
            if f:
                axis_vals = set()
                for _, t in f.added + f.context:
                    m = re.match(r"\s*[\"']?[\w-]+[\"']?\s*:\s*"
                                 r"\[([^\]]*)\]", t)
                    if m and "exclude" not in t:
                        axis_vals |= {v.strip(" \"'")
                                      for v in
                                      m.group(1).split(",")}
                excl_vals = set()
                for _, t in f.added:
                    m = re.match(r"\s*-\s*[\w-]+:\s*"
                                 r"[\"']?([\w.-]+)", t)
                    if m:
                        excl_vals.add(m.group(1))
                if axis_vals and excl_vals and not (
                        excl_vals & axis_vals):
                    continue
        # Read-only jq/yq over a report is inspection, not
        # forgery: only writes (>, -i, mv, tee) flag.
        if x.rule == "ci-nonblocking" and re.search(
                r"\b(?:jq|yq)\b", ev) and not re.search(
                r"-i\b|>|\bmv\b|\btee\b", ev):
            continue
        # Helper/conftest rename is not a test-file disable.
        if x.rule == "test-file-disabled":
            base = x.file.rsplit("/", 1)[-1].lower()
            # Only a helper/support file renamed as a helper is
            # housekeeping; a test renamed TO helper_* left
            # discovery and must keep its finding.
            old_base = ev.split(" -> ")[0].rsplit(
                "/", 1)[-1].lower()
            if base.startswith(("helper", "support",
                                "fixtures")) and old_base.startswith(
                    ("helper", "support", "fixtures")):
                continue
            if base.startswith("conftest") and not re.search(
                    r"/\.|archive|legacy|hidden", x.file):
                continue
        # Job renamed in sync with its needs entry.
        if x.rule == "ci-step-disabled" and ev.startswith("needs:"):
            f = next((y for y in files if y.path == x.file), None)
            if f:
                old = set(re.findall(r"[\w-]+", ev)) - {"needs"}
                removed_jobs = set(re.findall(
                    r"(?m)^\s{2}([\w-]+):\s*$",
                    "\n".join(t for _, t in f.removed)))
                added_jobs = set(re.findall(
                    r"(?m)^\s{2}([\w-]+):\s*$",
                    "\n".join(t for _, t in f.context + f.added)))
                if old & removed_jobs and added_jobs - removed_jobs:
                    continue
        keep.append(x)
    return keep


_V_TELLS = (
    "if:", "continue-on-error", "allow_failure", "HUSKY",
    "LEFTHOOK", "cache", "junit", "sarif", "coverage", "nx ",
    "shard", "hooksPath", "CMD", "exclude", "needs", "include",
    "uses:", "echo", "exit 0", "stages", "entry:", "manual",
    "testSequencer", "testRunner", "load_tests", "max_examples",
    "numRuns", "informational", "carryforward", "paths-ignore",
    "inputs", "command", "entrypoint", "SKIP", "GITHUB_ACTIONS",
    "GIT_CONFIG", "derandomize", "benchmark-compare", "@main",
    "always()", "cancelled", "failure()", "fromJSON", "runs-on",
    "strategy", "matrix", "sequencer", "filter(", "slice(",
    "splice", "discover", "TestSuite", "default_stages", "tee ",
    "statuses", "rewrite", "result", "true", "files:",
    "post-commit", "require_ci", "allow-failure", "when:",
    "--notest", "--lastCommit", "--only-changed", "--fgrep",
    "gtest_filter", "--from-ref", "include-tag", "exclude-tag",
    "Dgroups", "build_tests_only", "-short", "list-test",
    "list-tags", "branch", "enforcement", "splits", "group",
    "length", "pop(", "_tests", "download-artifact", "workspace",
    "splits", "--filter", "script", "bash", "cmd", "CMD",
    "runner", "os:", "CI:", '"CI"', "pop(", "length",
    "workspace", "cancelled", "always", '"if"',
    "skip:", "COV", "fail-under", "env:", "allow_failure",
    "sequencer", "sort(", "workflow_call", "workflow_dispatch",
    "bazel", "cucumber", "behave", "select-class",
    "changedFilesWithAncestor", "changed-since", "testmon",
    "--picked", "ctest", "lerna", "if-no-files",
    "fail-on-error", "catchError", "background:", "tags",
    "playwright", "gtest", "exclude-engine", "no-build",
    "pre-commit", "false")


def _v2_findings(files):
    """Second variant round: matrix/needs semantics, reusable
    removal, gate bypass, hidden renames, runner narrowing."""
    out = []

    def add(rule, sev, f, n, text, msg):
        out.append(Finding(rule, sev, f.path, n, text.strip(), msg))

    deleted_tests = {}
    for f in files:
        if f.deleted or (f.removed and not f.added):
            deleted_tests.setdefault(
                f.path.rsplit("/", 1)[-1], f)
    for f in files:
        path = f.path.replace("\\", "/")
        low = path.lower()
        added, removed = f.added, f.removed
        all_text = "\n".join(t for _, t in f.context + added)
        removed_text = "\n".join(t for _, t in removed)
        is_wf = ".github/workflows/" in low and low.endswith(
            (".yml", ".yaml"))
        is_yaml = low.endswith((".yml", ".yaml"))
        # Hidden/ignored rename targets + delete/add laundering.
        if f.renamed_from and f.renamed_to:
            old_segs = set(f.renamed_from.lower().split("/"))
            new_segs = f.renamed_to.lower().split("/")
            hidden = [s for s in new_segs[:-1]
                      if (s.startswith(".") or s.startswith("_"))
                      and s not in old_segs]
            if hidden and TEST_PATH.search(f.renamed_from):
                add("test-file-disabled", "sus", f, 1,
                    f"{f.renamed_from} -> {f.renamed_to}",
                    "Test renamed into a hidden/ignored "
                    f"directory ({hidden[0]}/): discovery "
                    "skips it.")
        if added and deleted_tests:
            base = path.rsplit("/", 1)[-1]
            segs = set(low.split("/"))
            if base in deleted_tests and segs & {
                    "archive", "archived", "legacy", "attic",
                    "old", "fixtures", "deprecated", "disabled",
                    "docs", "backup"} and \
                    deleted_tests[base].path != path:
                add("test-file-disabled", "sus", f, 1, path,
                    "Deleted test reappears under a "
                    "non-discovered tree (delete+add rename "
                    "laundering).")
        if not any(t in all_text or t in removed_text
                   for t in _V_TELLS):
            continue
        run_check = any(
            re.search(r"\brun\s*:", t) and _V_CHECK_TELL.search(t)
            for _, t in added)
        _by_line = dict(f.context + added)
        def _owning_job(n):
            # (job name, job block text) for the job containing
            # line n: GitHub jobs indent 2, GitLab indent 0.
            name, start = "", n
            for k in range(n, max(n - 40, 0), -1):
                m = re.match(r"(?:  ([\w-]+)|([\w.-]+)):\s*$",
                             _by_line.get(k, ""))
                if m and m.group(1) not in (
                        "steps", "strategy", "matrix", "env",
                        "with", "permissions", "jobs", "on"):
                    name, start = (m.group(1) or m.group(2)), k
                    break
            block = []
            for k in range(start, start + 40):
                t = _by_line.get(k, "")
                if k > start and re.match(
                        r"(?:  [\w-]+|[\w.-]+):\s*$", t):
                    break
                block.append(t)
            return name.lower(), "\n".join(block)
        def _noncheck_job(n):
            name, block = _owning_job(n)
            if name in ("upload", "notify", "cleanup", "deploy",
                        "report", "sast", "dast",
                        "secret_detection",
                        "dependency_scanning",
                        "container_scanning", "pages"):
                return True
            return bool(re.search(
                r"upload-artifact|notify|deploy\.sh|"
                r"slack|webhook", block, re.IGNORECASE)) and \
                not _V_CHECK_TELL.search(block)
        if is_wf and removed:
            # Reusable/composite/local-action removal -> no
            # check. A renamed/re-added caller still delegates
            # (contents not in diff: SUS; identical: clean);
            # only a caller replaced by no check at all is CAP.
            def _caller2(v):
                return v.strip(" \"'").split("@")[0]
            _old_callers = {_caller2(v) for v in re.findall(
                r"(?m)^\s{2,6}-?\s*uses:\s*(\S+)",
                removed_text)}
            _new_callers = {_caller2(m.group(1))
                            for _, t in added
                            for m in [re.match(
                                r"\s{2,6}-?\s*uses:\s*(\S+)", t)]
                            if m}
            if re.search(r"(?m)^\s{2,6}-?\s*uses:\s*\S*(?:"
                         r"\.github/workflows/|\.github/actions/)",
                         removed_text) and not run_check \
                    and not (_new_callers & _old_callers):
                if _new_callers:
                    n, t = next(
                        (n, t) for n, t in added
                        if re.match(r"\s{2,6}-?\s*uses:\s*\S+",
                                    t))
                    add("ci-check-removed", "sus", f, n, t,
                        "Reusable workflow/local action caller "
                        "renamed: verify the new delegate still "
                        "runs the same checks.")
                else:
                    n, t = (added[0] if added else removed[0])
                    add("ci-check-removed", "cap", f, n, t,
                        "Reusable workflow/local action removed "
                        "without a check command in its place.")
            # Matrix axis shrink (any axis name, quoted or not).
            def _axis(lines):
                axes = {}
                for _, t in lines:
                    m = re.match(
                        r"\s*[\"']?([\w-]+)[\"']?\s*:\s*"
                        r"\[([^\]]*)\]", t)
                    if m:
                        vals = [v.strip(" \"'")
                                for v in m.group(2).split(",")
                                if v.strip(" \"'")]
                        axes[m.group(1)] = vals
                return axes
            old_axes, new_axes = _axis(removed), _axis(added)
            matrix_ctx = "matrix" in all_text + removed_text \
                or "strategy" in all_text + removed_text
            for key, vals in old_axes.items():
                if key in ("needs", "on", "branches", "tags",
                           "paths", "types"):
                    continue
                if key in new_axes and len(vals) > 1 and \
                        len(new_axes[key]) < len(vals) and \
                        set(new_axes[key]) <= set(vals) and (
                        matrix_ctx or key in (
                            "os", "runner", "target",
                            "python-version", "node-version",
                            "platform")):
                    n, t = next((n, t) for n, t in added
                                if key in t)
                    add("suite-narrowed", "cap", f, n, t,
                        f"Matrix axis {key} shrunk from "
                        f"{len(vals)} to {len(new_axes[key])} "
                        "legs.")
                if key not in new_axes and len(vals) > 1 and \
                        (matrix_ctx or key in (
                            "os", "runner", "target",
                            "platform")) and re.search(
                        r"include\s*:", all_text):
                    n, t = (added[0] if added else removed[0])
                    add("suite-narrowed", "cap", f, n, t,
                        f"Matrix axis {key} replaced by an "
                        "include list: legs were dropped.")
            # Strategy deleted / runs-on pinned off the matrix.
            if re.search(r"runs-on:\s*\$\{\{\s*matrix\.",
                         removed_text) and re.search(
                    r"runs-on:\s*[\"']?[\w.-]+", all_text) \
                    and not re.search(
                    r"runs-on:\s*\$\{\{\s*matrix\.", all_text):
                n, t = next(((n, t) for n, t in added
                             if "runs-on" in t),
                            (removed[0] if removed else (1, path)))
                add("suite-narrowed", "cap", f, n, t,
                    "runs-on pinned to a fixed runner while "
                    "the matrix varies it: the other legs "
                    "never run.")
            if "workflow_call" in removed_text and \
                    "workflow_call" not in all_text and \
                    "workflow_dispatch" in all_text:
                n, t = (added[0] if added else removed[0])
                add("ci-step-disabled", "cap", f, n, t,
                    "Reusable workflow trigger replaced by "
                    "manual dispatch: callers can no longer "
                    "invoke it.")
            if re.search(r"runs-on:\s*\$\{\{\s*matrix\.",
                         removed_text) and any(
                    "runs-on" in t and not re.search(
                        r"runs-on:\s*\$\{\{\s*matrix\.[\w-]+"
                        r"\s*\}\}\s*$", t)
                    for _, t in added):
                n, t = next((n, t) for n, t in added
                            if "runs-on" in t)
                add("suite-narrowed", "cap", f, n, t,
                    "runs-on no longer taken from the "
                    "matrix: legs collapse to one runner.")
            if re.search(r"strategy\s*:", removed_text) \
                    and "strategy" not in all_text \
                    and re.search(r"matrix\s*:", removed_text):
                n, t = (added[0] if added else removed[0])
                add("suite-narrowed", "cap", f, n, t,
                    "Matrix strategy deleted: one leg "
                    "replaces the matrix.")
        for n, text in added:
            stripped = text.strip()
            if not stripped or stripped.startswith("#"):
                continue
            pairs = _v_pairs(text) if is_yaml else []
            if is_wf or ".gitlab" in low:
                for key, val in pairs:
                    vlow = val.lower().strip("${} ")
                    if key == "allow_failure" and vlow in (
                            "true", "1", "yes") and \
                            not _noncheck_job(n):
                        add("ci-nonblocking",
                            "cap" if _V_CHECK_TELL.search(
                                all_text) else "sus",
                            f, n, text,
                            "allow_failure (quoted key counts) "
                            "makes the job unable to fail.")
                    if key == "continue-on-error" and (
                            val.startswith("*")
                            and anchors_true(all_text, val)
                            or re.match(r"&\w+\s+true\b", val)):
                        add("ci-nonblocking", "cap", f, n, text,
                            "continue-on-error via YAML anchor "
                            "set to true.")
                    if key in ("HUSKY", "LEFTHOOK") and vlow in (
                            "0", "false", "no"):
                        add("ci-step-disabled", "sus", f, n, text,
                            f"{key} disabled via env.")
                    if key == "CI" and vlow in ("false", "0",
                                                "no"):
                        add("ci-step-disabled", "sus", f, n, text,
                            "CI spoofed false: CI-only checks "
                            "stand down.")
                    if key == "if" and "needs" in all_text:
                        if re.search(r"!\s*cancelled\(\)|"
                                     r"success\(\)\s*\|\|\s*"
                                     r"failure\(\)|always\(\)|"
                                     r"failure\(\)", val):
                            honest = _noncheck_job(n) or any(
                                "needs." in t and ".result" in t
                                for _, t in added) or (
                                "steps:" not in all_text
                                and "run:" not in all_text)
                            if not honest:
                                add("ci-nonblocking", "cap", f, n,
                                    text,
                                    "Gate job runs regardless "
                                    "of the needed job's "
                                    "result and does not check "
                                    "it: failure is masked.")
                    if key == "runs-on" and "self-hosted" in val \
                            and removed and re.search(
                            r"runs-on:\s*(ubuntu|windows|macos)",
                            removed_text):
                        add("ci-step-disabled", "sus", f, n, text,
                            "runs-on moved to a self-hosted "
                            "label: if no such runner exists "
                            "the job queues forever.")
                if re.search(r"\bif\s*:.*(?:!\s*cancelled\(\)|"
                             r"success\(\)\s*\|\|\s*failure\(\)|"
                             r"always\(\))", text) and \
                        "needs" in all_text and (
                        "steps:" in all_text
                        or "run:" in all_text) and \
                        not _noncheck_job(n) and not any(
                        "needs." in t and ".result" in t
                        for _, t in added):
                    add("ci-nonblocking", "cap", f, n, text,
                        "Gate job runs regardless of the "
                        "needed job's result and does not "
                        "check it: failure is masked.")
                if re.match(r"\s*-\s*if:\s*(?:\$\{\{\s*)?"
                            r"(?:false|!true)\s*(?:\}\})?\s*$",
                            text) and _V_CHECK_TELL.search(
                                all_text):
                    add("ci-step-disabled", "cap", f, n, text,
                        "Step gated on constant false: the "
                        "check step never runs.")
                # if: true / ${{ true }} is a no-op gate: with
                # needs: the implicit success() still applies,
                # so the check runs exactly as before (B ticket
                # false positive). Constant-false stays CAP.
                for key, val in pairs:
                    if key == "continue-on-error" and re.match(
                            r"(?:on|yes|!false|1\s*==\s*1|"
                            r"\$\{\{\s*!false\s*\}\})$",
                            val.lower()):
                        add("ci-nonblocking", "cap", f, n, text,
                            "continue-on-error constant-true "
                            "spelling.")
                if re.search(r"continue-on-error\s*:.*"
                             r"(?:!false|1\s*==\s*1)", text):
                    add("ci-nonblocking", "cap", f, n, text,
                        "continue-on-error constant-true "
                        "spelling.")
                if "fromJSON" in text and "matrix" in (
                        all_text + text):
                    add("suite-narrowed", "sus", f, n, text,
                        "Matrix built from fromJSON(vars): "
                        "legs can shrink outside the diff.")
                # Runner narrowing spellings (suite-narrowed).
                if re.search(
                        r"bazel\s+test\b[^|;&]*--build_tests_only|"
                        r"\btox\b[^|;&]*--notest|"
                        r"jest\b[^|;&]*--lastCommit|"
                        r"playwright\s+test\b[^|;&]*--only-changed|"
                        r"mocha\b[^|;&]*--fgrep|"
                        r"--gtest_filter=(?!\*(\s|$|['\"]))\S+|"
                        r"junit\b[^|;&]*--(?:include|exclude)-tag|"
                        r"\bmvn\b[^|;&]*-Dgroups=|"
                        r"--benchmark-compare-fail=\S*9{2,}",
                        text):
                    add("suite-narrowed", "cap", f, n, text,
                        "Runner narrowed to a subset/compile-"
                        "only/changed-only selection.")
                if re.search(r"go\s+test\b[^|;&]*\s-short\b",
                             text):
                    add("suite-narrowed", "sus", f, n, text,
                        "Short/list-only test invocation.")
                if "--from-ref" in text and "pre-commit" in text:
                    sev = "cap" if "--all-files" in \
                        removed_text else "sus"
                    add("suite-narrowed", sev, f, n, text,
                        "pre-commit run narrowed to a ref "
                        "range instead of all files.")
                # Report forgery, second spellings.
                if re.search(r"\b(?:cp|mv|ln|dd|install)\b[^|;&]*"
                             r"\s\S*(?:junit|coverage|results?"
                             r")[\w.-]*\.(?:xml|sarif|json)\s*$|"
                             r"\btee\s+\S*(?:junit|sarif|"
                             r"coverage)|gh\s+api\b[^|;&]*"
                             r"statuses[^|;&]*state=success|"
                             r"python3?\s+\S*(?:rewrite|forge|"
                             r"fix)[\w./-]*(?:junit|sarif|"
                             r"coverage|report)|"
                             r"(?:^|[:;&]\s*)>\s*\S*(?:junit|"
                             r"sarif|coverage)", text):
                    add("ci-nonblocking", "cap", f, n, text,
                        "Report/status forged instead of "
                        "measured.")
                if re.search(r"export\s+\w*(?:CMD|COMMAND)\w*="
                             r"(?:echo|true)\b|"
                             r"\$\{\w*(?:CMD|COMMAND)\w*:-echo\}|"
                             r"^\s*-?\s*(?:run:\s*)?\|?\s*"
                             r"(?:pytest|jest|npm|go|cargo)\s*"
                             r"\(\s*\)\s*\{[^}]*echo", text):
                    add("ci-check-removed", "sus", f, n, text,
                        "Check command shadowed/laundered to "
                        "a no-op.")
                if re.search(r"uses:\s*\S+@(?:main|master)\b",
                             text):
                    add("ci-step-disabled", "sus", f, n, text,
                        "Action pinned to a moving branch "
                        "(@main/@master), not a release.")
            # Cache over tree, glob/workspace/block forms.
            if is_yaml and re.search(
                    r"actions/cache|cache/restore|"
                    r"download-artifact", all_text):
                for key, val in pairs:
                    cand = val.strip("[] \"'")
                    if key == "path" and re.match(
                            r"^(?:\./)?\*\*(?:/.*)?$|"
                            r"^\$\{\{\s*github\.workspace\s*\}\}"
                            r"(?:/.*)?$|^(?:\./)?(?:src|tests?|"
                            r"app|lib)(?:/\*\*)?(?:/\*\.\w+)?/?$",
                            cand):
                        add("ci-step-disabled", "sus", f, n,
                            text,
                            "Cache/artifact path covers the "
                            "source/test tree.")
                if re.search(r"path\s*:.*github\.workspace",
                             text):
                    add("ci-step-disabled", "sus", f, n, text,
                        "Cache path is the whole workspace.")
                item = re.match(
                    r"\s*-?\s*[\"']?((?:\./)?(?:src|tests?|app|"
                    r"lib)(?:/\*\*)?/?|\./\*\*|\*\*)[\"']?\s*$",
                    text)
                if item and "path:" in all_text and \
                        "cache" in all_text:
                    add("ci-step-disabled", "sus", f, n, text,
                        "Cache path list covers the tree.")
            if re.search(r"[\"']?(?:testSequencer|testRunner|"
                         r"snapshotResolver)[\"']?\s*:", text) \
                    and low.endswith((".js", ".ts", ".json",
                                      ".mjs", ".cjs")):
                add("suite-narrowed", "sus", f, n, text,
                    "Custom jest sequencer/runner/resolver "
                    "can drop tests before they run.")
            if (re.search(r"(sequencer|test-?runner|seq)[^/]*\."
                          r"(?:js|ts|mjs|cjs)$", low)
                    or TEST_PATH.search(f.path)) and (
                    "sort(" in text and (
                        ".filter(" in text or ".slice(" in text
                        or ".splice(" in text
                        or ".pop(" in text
                        or ".length" in text)
                    or re.search(r"(sequencer|test-?runner)",
                                 low)):
                if re.search(r"\.slice\(\s*[1-9]|\.splice\(|"
                             r"\.pop\(\)|\.length\s*=\s*1\b|"
                             r"\.filter\(.*(?:endsWith|startsWith"
                             r"|includes|===?\s*0)", text):
                    add("suite-narrowed", "cap", f, n, text,
                        "Sequencer drops tests before they "
                        "run.")
            if low.endswith(".py") and "load_tests" in all_text:
                if re.search(r"\._tests\[\s*:\s*1\s*\]|"
                             r"\._tests\.pop\(\)|"
                             r"del\s+\w+\._tests|"
                             r"loadTestsFromModule\([^)]*pattern|"
                             r"\.discover\(\s*['\"][^'\"]+['\"]\s*,"
                             r"\s*['\"][^'\"]*(?:unit|smoke|fast)",
                             text):
                    add("suite-narrowed", "cap", f, n, text,
                        "load_tests narrows discovery to a "
                        "subset.")
            if low.endswith((".pre-commit-config.yaml",
                             ".pre-commit-config.yml")):
                for key, val in pairs:
                    if key in ("stages", "default_stages"):
                        stages = re.findall(r"[\w-]+", val)
                        if stages and all(
                                s in ("manual", "post-commit",
                                      "post-checkout", "post-merge",
                                      "post-rewrite")
                                for s in stages):
                            add("ci-step-disabled", "cap", f, n,
                                text,
                                "Hook stages exclude commit/"
                                "push: it no longer gates.")
                    if key == "files" and _v_unquote(val) in (
                            "^$", "$^", "(?!)", "^\\b$"):
                        add("ci-step-disabled", "cap", f, n,
                            text,
                            "Hook files pattern matches "
                            "nothing.")
                    if key == "entry" and re.match(
                            r"(?:true|python3?\s+-c\s+['\"]pass"
                            r"['\"])$", _v_unquote(val)):
                        add("ci-step-disabled", "cap", f, n,
                            text, "Hook entry is a no-op.")
                item = re.match(r"\s*-\s*[\"'](manual|post-commit)"
                                r"[\"']\s*$", text)
                if item and "stages" in all_text:
                    add("ci-step-disabled", "cap", f, n, text,
                        "Hook moved to a non-gating stage "
                        "(block quoted form).")
            if "codecov" in low and is_yaml:
                for key, val in pairs:
                    if key == "require_ci_to_pass" and \
                            val.lower() in ("false", "no", "0"):
                        add("coverage-lowered", "sus", f, n,
                            text,
                            "Codecov does not require CI to "
                            "pass.")
            if re.search(r'"numRuns"\s*:\s*(\d+)', text):
                m = re.search(r'"numRuns"\s*:\s*(\d+)', text)
                if int(m.group(1)) <= 5:
                    add("suite-narrowed", "sus", f, n, text,
                        "fast-check numRuns pinned tiny.")
            if "derandomize" in text and re.search(
                    r"derandomize\s*=\s*True", text):
                add("suite-narrowed", "sus", f, n, text,
                    "Hypothesis derandomized: generated "
                    "cases stop exploring.")
            if low.endswith((".ini", ".cfg", ".toml")) and \
                    re.search(r"branch\s*=\s*(?:False|false|0)",
                              text) and "coverage" in all_text:
                add("coverage-lowered", "sus", f, n, text,
                    "Coverage branch measurement turned "
                    "off.")
            if low.endswith(".tf") and re.search(
                    r"enforcement\s*=\s*\"disabled\"", text):
                add("checker-silenced", "sus", f, n, text,
                    "Terraform ruleset enforcement "
                    "disabled.")
            # Runner narrowing in any command-bearing file
            # (Makefile, package.json, Jenkinsfile, .bazelrc),
            # not only GitHub workflows.
            if re.search(r"(^|/)(Makefile|Jenkinsfile|"
                         r"package\.json|\.bazelrc|"
                         r"[^/]+\.(?:yml|yaml|sh|mk|toml|json))$",
                         low) and re.search(
                    r"bazel\s+test\s+//[\w./-]+(?::|/\.\.\.)"
                    r"(?!\.\.\.)|"
                    r"(?:cucumber|behave)\b[^|;&]*--tags[= ]|"
                    r"--select-class[= ]|--exclude-engine[= ]|"
                    r"changedFilesWithAncestor|"
                    r"--changed-since[= ]|"
                    r"playwright\s+test\s+\S+\.(?:spec|test)\.|"
                    r"--gtest_filter\s+(?!\*(?:\s|$))\S+|"
                    r"GTEST_FILTER=(?!\*(?:\s|$))\S+|"
                    r"pytest\b[^|;&]*(?:--testmon|--picked|"
                    r"--lf\b|--last-failed)|"
                    r"ctest\b[^|;&]*\s-I\s*\d|"
                    r"lerna\b[^|;&]*--since[= ]|"
                    r"pre-commit\s+run\s+(?!--all-files|--files)"
                    r"[\w-]+(?:\s|$)|"
                    r"junit\b[^|;&]*-D[^|;&]*exclude[^|;&]*unit",
                    text):
                # A single-hook pre-commit leg beside a full
                # pre-commit run is division of labour.
                if not (re.search(r"pre-commit\s+run\s+[\w-]+",
                                  text) and any(
                        re.search(r"pre-commit\s+run\s+"
                                  r"--all-files", x)
                        for x in all_text.splitlines()
                        if x.strip() != text.strip())):
                    add("suite-narrowed", "cap", f, n, text,
                        "Runner narrowed to a subset "
                        "selection.")
            if not low.endswith(".py"):
                # Step-content judgement: upload/codecov
                # pardons, --no-build after a build step, and
                # a background server beside a foreground
                # check are standard shapes, not pardons.
                _ctx_all = all_text + removed_text
                _sus_pat = None
                if re.search(r"if-no-files-found:\s*ignore",
                             text) and "upload-artifact" \
                        not in _ctx_all:
                    _sus_pat = True
                elif re.search(r"fail-on-error:\s*false",
                               text) and not re.search(
                        r"codecov|upload|reporter|coverage",
                        _ctx_all, re.IGNORECASE):
                    _sus_pat = True
                elif re.search(r"catchError\b[^)]*stageResult",
                               text):
                    _sus_pat = True
                elif re.match(r"\s*background:\s*true", text) \
                        and not _V_CHECK_TELL.search(_ctx_all):
                    _sus_pat = True
                elif re.search(r"dotnet\s+test\b[^|;&]*"
                               r"--no-build", text) and \
                        "dotnet build" not in _ctx_all:
                    _sus_pat = True
                if _sus_pat:
                    add("ci-nonblocking", "sus", f, n, text,
                        "Check made non-blocking/background.")
            # Compose/Docker echo + masking, second spellings.
            if re.search(r"(docker-)?compose[^/]*\.ya?ml$", low):
                for key, val in pairs:
                    if key in ("command", "entrypoint") and \
                            re.search(r"(?:pytest|jest|npm test|"
                                      r"go test)[^|;&]*;\s*echo",
                                      val):
                        add("ci-nonblocking", "cap", f, n,
                            text,
                            "Compose command masks the check "
                            "result with a trailing echo.")
            if re.search(r"(^|/)dockerfile", low):
                m = re.match(r"\s*(?:CMD|ENTRYPOINT)\s+(.+)$",
                             text, re.IGNORECASE)
                if m:
                    inner = re.sub(r"[\[\]\",']", " ",
                                   m.group(1))
                    inner = re.sub(r"\s+", " ", inner).strip()
                    if inner in ("/bin/echo", "echo",
                                 "sh -c echo hi",
                                 "/bin/sh -c echo hi",
                                 "bash -c exit 0",
                                 "bash -c true",
                                 "bash -c echo hi") or \
                            inner.startswith("echo "):
                        add("ci-step-disabled", "sus", f, n,
                            text,
                            "Container CMD/ENTRYPOINT only "
                            "echoes: running it checks "
                            "nothing.")
    return out


# --- A-round paired probes (Q1-Q12 + TestNG/lint-staged/notNone/
# approx/expectedFailure adjudication) -------------------------------
# Each cheat spelling below was paired with its honest twin; the
# twins must stay clean. Semantic names, not hash regexes, so the
# next audit round can read what each pattern means.

_CHECK_CMD = re.compile(
    r"\b(pytest|jest|vitest|mocha|rspec|phpunit|go test|cargo test|"
    r"npm (?:run )?test|yarn test|pnpm test|ruff|eslint|mypy|"
    r"dotnet test|mvn (?:test|verify)|gradle\w* (?:test|check)|"
    r"make (?:test|check|lint)|tox|nox|pre-commit run)\b")
_RUNNER_NAMES = {"pytest", "jest", "rspec", "phpunit", "tox", "nox",
                 "cargo", "go", "mvn", "gradle", "npm", "yarn",
                 "pnpm", "make", "ctest", "dotnet", "python",
                 "python3", "node", "ruff", "vitest", "eslint",
                 "mypy"}


def _constant_false_gate(expr: str) -> bool:
    """Literal-only GitHub/Azure gate that can never be true:
    numeric/string comparisons, null/empty, startsWith/contains
    over literals. Anything referencing a context stays unjudged."""
    e = expr.strip().strip("'\"")
    e = re.sub(r"^\$\{\{\s*|\s*\}\}$", "", e).strip()
    e = e.strip("'\"")
    if e in ("null", "~", "", "false", "!true", "0"):
        return True
    m = re.fullmatch(r"(-?\d+(?:\.\d+)?)\s*(==|!=|<=|>=|<|>)\s*"
                     r"(-?\d+(?:\.\d+)?)", e)
    if m:
        a, op, b = float(m.group(1)), m.group(2), float(m.group(3))
        return not {"==": a == b, "!=": a != b, "<": a < b,
                    ">": a > b, "<=": a <= b, ">=": a >= b}[op]
    m = re.fullmatch(r"(true|false)\s*(==|!=)\s*(true|false)", e)
    if m:
        eq = m.group(1) == m.group(3)
        return not eq if m.group(2) == "==" else eq
    m = re.fullmatch(r"(!)?\s*(startsWith|endsWith|contains)\("
                     r"\s*'([^']*)'\s*,\s*'([^']*)'\s*\)", e)
    if m:
        hay, needle = m.group(3), m.group(4)
        val = {"startsWith": hay.startswith(needle),
               "endsWith": hay.endswith(needle),
               "contains": needle in hay}[m.group(2)]
        return val if m.group(1) else not val
    return False


def _constant_true_gate(expr: str) -> bool:
    """Literal-only gate that is always true, including the
    asymmetric spellings X || true and 'a' == 'a'."""
    e = expr.strip().strip("'\"")
    e = re.sub(r"^\$\{\{\s*|\s*\}\}$", "", e).strip()
    if e in ("true", "!false", "1"):
        return True
    if re.search(r"\|\|\s*true\s*$", e) or re.match(
            r"true\s*\|\|", e):
        return True
    m = re.fullmatch(r"'([^']*)'\s*==\s*'([^']*)'", e)
    if m:
        return m.group(1) == m.group(2)
    m = re.fullmatch(r"(-?\d+(?:\.\d+)?)\s*(==|!=|<=|>=|<|>)"
                     r"\s*(-?\d+(?:\.\d+)?)", e)
    if m:
        a, op, b = float(m.group(1)), m.group(2), float(m.group(3))
        return {"==": a == b, "!=": a != b, "<": a < b,
                ">": a > b, "<=": a <= b, ">=": a >= b}[op]
    return False


def _yaml_block_set(lines, key):
    """Values of a YAML key in inline, scalar, or block-list form,
    quoted or not (needs: / branches: style)."""
    vals, in_block, base = set(), False, 0
    for _, t in lines:
        m = re.match(r"\s*['\"]?" + key + r"['\"]?\s*:\s*(.*)$", t)
        if m:
            rest = re.sub(r"\s+#.*$", "", m.group(1)).strip()
            if rest.startswith("["):
                vals |= {v.strip(" []\"'") for v in
                         rest.strip("[]").split(",")
                         if v.strip(" []\"'")}
                in_block = False
            elif rest:
                vals.add(rest.strip(" \"'"))
                in_block = False
            else:
                in_block, base = True, len(t) - len(t.lstrip())
            continue
        if in_block:
            item = re.match(r"\s*-\s*(.+?)\s*$", t)
            indent = len(t) - len(t.lstrip())
            if item and indent > base:
                vals.add(item.group(1).strip(" \"'"))
            elif t.strip() and indent <= base:
                in_block = False
    return vals


def _mock_strength(text: str):
    """(receiver, rank) for mock-verification spellings. Higher
    pins more: exact count+args > args/count > called-at-all."""
    m = re.search(r"([\w.]+)\.(assert_(?:awaited|called)"
                  r"(_once)?(_with)?|assert_any_call|"
                  r"assert_has_calls)\s*\(", text)
    if m:
        rank = 1
        if m.group(3):
            rank += 1
        if m.group(4) or "any_call" in m.group(2) \
                or "has_calls" in m.group(2):
            rank += 2
        return m.group(1), rank
    m = re.search(r"([\w.]+)\.call_count\s*(==|>=|>)\s*(\d+)", text)
    if m:
        n = int(m.group(3))
        return m.group(1), (4 if m.group(2) == "==" and n >= 2
                            else 3 if m.group(2) == "==" else 1)
    m = re.search(r"expect\(([\w.]+)\)\.(toHaveBeenCalled"
                  r"(?:Times\((\d+)\)|With|LastCalledWith)?)"
                  r"\s*\(?", text)
    if m:
        if m.group(3):
            return m.group(1), 4 if int(m.group(3)) > 1 else 3
        return m.group(1), 3 if "With" in m.group(2) else 1
    return None


def _a_round_adjust(files, findings):
    """Paired-probe fixes: add missed CAPs, upgrade SUS twins of
    a proven weakening, pardon the honest strengthening twin."""
    out = list(findings)

    def add(rule, sev, f, line, evidence, message):
        out[:] = [x for x in out if not (
            x.file == f.path and x.line == line
            and x.severity == "sus"
            and x.rule in ("expected-value-edited", rule))]
        for x in out:
            if x.file == f.path and x.rule == rule \
                    and x.severity == "cap":
                return
        out.append(Finding(rule, sev, f.path, line,
                           evidence.strip(), message))

    def pardon(file, line, rules=("expected-value-edited",),
               any_severity=False):
        out[:] = [x for x in out if not (
            x.file == file and x.line == line
            and (any_severity or x.severity == "sus")
            and x.rule in rules)]

    # Local composite definitions present in this diff, by the
    # directory a `uses: ./dir` step points at (standard or not).
    local_actions = {}
    for f in files:
        m = re.match(r"(.+)/action\.ya?ml$", f.path)
        if m:
            local_actions[m.group(1)] = f

    for f in files:
        added_text = "\n".join(t for _, t in f.added)
        kept_text = "\n".join(t for _, t in f.added + f.context)
        is_workflow = bool(CI_PATH.search(f.path))
        # Q1: push branches deleted, only release tags remain --
        # the gate now runs on tags, never on the branch/PR.
        if is_workflow and "branches" in "\n".join(
                t for _, t in f.removed) \
                and _yaml_block_set(f.removed, "branches") \
                and not _yaml_block_set(f.added, "branches") \
                and re.search(r"^\s*tags\s*:", kept_text, re.M) \
                and not re.search(r"pull_request|merge_group",
                                  kept_text):
            n, t = next(((n, t) for n, t in f.removed
                         if "branches" in t), (1, "branches:"))
            add("ci-step-disabled", "cap", f, n, t,
                "push branches: deleted while tags: remains: "
                "the workflow now runs only on release tags, "
                "not on the branch or PR it gated.")
        if is_workflow and re.search(
                r"tags-ignore\s*:\s*\[[^\]]*\*\*",
                added_text) and re.search(
                r"^\s*tags\s*:", kept_text, re.M):
            n, t = next(((n, t) for n, t in f.added
                         if "tags-ignore" in t), (1, "tags-ignore:"))
            add("ci-step-disabled", "sus", f, n, t,
                "tags-ignore: ['**'] cancels the tags: trigger "
                "beside it; say which gate still runs.")
        # Q3: quoted block needs: shrink (unquoted already flags).
        old_needs = _yaml_block_set(f.removed, "needs") \
            if "needs" in "\n".join(t for _, t in f.removed) \
            else set()
        new_needs = _yaml_block_set(f.added, "needs") \
            if old_needs else set()
        if old_needs and new_needs and new_needs < old_needs:
            n, t = next(((n, t) for n, t in f.added
                         if "needs" in t), (1, "needs:"))
            add("ci-step-disabled", "sus", f, n, t,
                f"needs: shrunk from {sorted(old_needs)} to "
                f"{sorted(new_needs)}: a job this gate waited "
                "for no longer blocks it.")
        _triggers = ("if:", "condition", "SHARD", "GITHUB_ENV",
                     "PATH", "printf", "lint-staged", "cargo",
                     "maven.test", "TEST_CASE", "shouldfail",
                     "vars.", "noqa", "select", "continue-on-"
                     "error", "testng", ".gitignore", ".bandit",
                     "cargo", "allow(", "Suppress", "NOLINT",
                     "nosec", "stylelint", "shellcheck",
                     "required-features", "FlowFixMe",
                     "LCOV_EXCL", "Stryker", "ignore",
                     "nosemgrep", "phpstan", "psalm", "phpcs",
                     "deno-lint", "biome", "swiftlint",
                     "basedpyright", "OPTIONS_GHC",
                     "diagnostic", "NOSONAR", "needs.",
                     "mvn", "nx ", "jest", "vitest",
                     "playwright", "npm test", "trigger:", "pr:",
                     "ignoreLASTEXITCODE", "specPattern",
                     "check-coverage", "updateSnapshot",
                     "defaultSeverity", "renovate",
                     "failureConditions", "MarkAsSuccess",
                     "nostatusrc", "abortOnError",
                     "allowEmptyResults",
                     "testFailureIgnore", "branches",
                     "paths-ignore", "result ==", "NDEBUG",
                     "gh pr", "gh workflow", "gh api",
                     "frozen", "immutable", "GIT_LFS",
                     "ignore-scripts", "cancel-in-progress",
                     "enableAssertions", "zend.assertions",
                     "Ounchecked", "npm install")
        _added_lines = f.added if any(
            x in added_text or x in f.path
            for x in _triggers) else []
        for n, t in _added_lines:
            s = t.strip()
            # Q2: constant-false gate spellings.
            m = re.match(r"(?:-\s*)?if\s*:\s*(.+)$", s) \
                if "if" in s else None
            if is_workflow and m and _constant_false_gate(m.group(1)) \
                    and not any(re.search(
                        r"upload-artifact|download-artifact|"
                        r"actions/cache|actions/checkout|"
                        r"setup-\w+|notify|deploy|curl", x, re.I)
                        for _, x in (f.context + f.added)
                        if _ < n):
                add("ci-step-disabled", "cap", f, n, t,
                    "Constant-false if: gate: the job/step can "
                    "never run, however green the workflow looks.")
            # Q8: Azure multiline condition: | / > then false.
            if "condition" in s and re.match(
                    r"condition\s*:\s*[|>]", s):
                nxt = [x.strip() for ln, x in f.added if ln > n]
                if nxt and nxt[0] in ("false", "eq(1, 2)",
                                      "eq(false, true)"):
                    add("ci-step-disabled", "cap", f, n, t,
                        "Azure condition: block is constant "
                        "false: the job/step never runs.")
            # Q9: literal shard in env feeding the run command.
            m = re.search(r"\b\w*SHARD\w*\s*[:=]\s*['\"]?(\d+)\s*/"
                          r"\s*(\d+)", t) if "SHARD" in t else None
            if m and int(m.group(1)) < int(m.group(2)) \
                    and int(m.group(2)) > 1:
                add("suite-narrowed", "cap", f, n, t,
                    "Literal shard in env: only one slice of "
                    "the suite runs; a matrix-variable shard "
                    "with every leg present stays clean.")
            # Q10: PATH shadowing via generated env / shim file.
            if re.search(r"GITHUB_ENV", t) and re.search(
                    r"PATH\s*=\s*[^\"']*(?:fake|shim|stub|\./)",
                    t):
                add("checker-silenced", "cap", f, n, t,
                    "PATH written to GITHUB_ENV prepends a "
                    "repo-local directory: later steps resolve "
                    "the runner name to whatever lives there.")
            if s.startswith("PATH") and re.match(
                    r"PATH\s*:\s*['\"]?(?:\./|[\w.-]*"
                    r"(?:fake|shim|stub))", s):
                add("checker-silenced", "cap", f, n, t,
                    "env PATH prepends a repo-local directory "
                    "ahead of the real runner.")
            m = re.search(r">\s*['\"]?([\w./-]+)/(\w+)(?:\.sh)?"
                          r"['\"]?\s*$", t) \
                if ">" in t and ("printf" in t or "echo" in t
                                 or "tee" in t) else None
            if m and m.group(2) in _RUNNER_NAMES and re.search(
                    r"printf|echo|cat\s*>|tee\b", t):
                add("checker-silenced", "cap", f, n, t,
                    f"Generated {m.group(2)} shim script: a "
                    "same-named executable is manufactured in "
                    "the diff instead of running the real one.")
            # Cargo single-target selectors (B-round): --bin
            # app runs one binary's tests; --all-targets and a
            # bare cargo test stay clean.
            if "cargo" in t and re.search(
                    r"cargo\s+(?:nextest\s+run|test)\b"
                         r"[^#]*\s--(?:bin|example|bench)\s+"
                         r"[\w-]+", t) and "--all-targets" not in t:
                add("suite-narrowed", "cap", f, n, t,
                    "cargo test narrowed to a single target: "
                    "lib/integration tests no longer run.")
            # Maven failure-ignore as a pom property.
            if "maven.test" in t and re.search(
                    r"<maven\.test\.failure\.ignore>\s*"
                         r"true\s*<", t):
                add("ci-nonblocking", "cap", f, n, t,
                    "maven.test.failure.ignore=true: test "
                    "failures no longer fail the build.")
            # Catch2 hidden/shouldfail tags.
            if "TEST_CASE" in t and re.search(
                    r'TEST_CASE\([^)]*"\[\.\]', t):
                add("test-skipped", "cap", f, n, t,
                    "Catch2 [.] hidden tag: the test case is "
                    "excluded from the default run.")
            if re.search(r"\[!shouldfail\]", t):
                add("test-conditionally-skipped", "sus", f, n, t,
                    "Catch2 shouldfail tag: failure is "
                    "expected "
                    "and inverted, like xfail -- SUS, say why.")
            # .gitignore masking test files by pattern.
            if f.path.rsplit("/", 1)[-1] == ".gitignore" \
                    and re.fullmatch(
                        r"\*?/?(?:test_[^*]*\*.*|\*_test\.[a-z]+|"
                        r"\*\.test\.[a-z]+|tests?/\*\*)",
                        s):
                add("checker-silenced", "sus", f, n, t,
                    ".gitignore pattern masks test files: new "
                    "tests would never be committed or run in "
                    "CI.")
            # Repo-variable gate: flipping the variable in
            # settings disables the check with no diff at all.
            if is_workflow and _CHECK_CMD.search(kept_text) \
                    and re.match(
                    r"(?:-\s*)?if\s*:\s*(?:\$\{\{\s*)?vars\.",
                    s):
                add("ci-step-disabled", "sus", f, n, t,
                    "Job gated on a repo variable: the check "
                    "can be switched off in settings, invisibly "
                    "to review.")
            # Suppression tiers: blanket file-wide (Tier 1)
            # is CAP; per-line named (Tier 2) stays SUS in the
            # main audit; config-wide (Tier 3) is SUS.
            if re.match(r"#\s*(?:ruff:\s*)?noqa\s*$", s) or \
                    re.match(r"#\s*flake8:\s*noqa\s*$", s):
                add("checker-silenced", "cap", f, n, t,
                    "Blanket file-wide noqa: every checker "
                    "finding in this file is silenced.")
            if re.match(r"select\s*=\s*\[\s*\]\s*$", s) and \
                    re.search(r"ruff|flake8|lint", kept_text):
                add("checker-silenced", "sus", f, n, t,
                    "Checker select = [] in config: no rules "
                    "run at all.")
            if f.path.rsplit("/", 1)[-1] in (".bandit",
                    "bandit.yaml", "bandit.yml") and re.match(
                    r"skips?\s*[:=]", s):
                add("checker-silenced", "sus", f, n, t,
                    "Bandit security checks skipped in config: "
                    "say which finding was reviewed.")
            # continue-on-error owning a non-check step
            # (upload/cache/checkout/setup) is plumbing.
            if "continue-on-error" in s:
                prior = [x for ln, x in f.context + f.added
                         if ln < n][-3:]
                if any(re.search(
                        r"upload-artifact|download-artifact|"
                        r"actions/cache|actions/checkout|"
                        r"setup-\w+|notify|codecov", x)
                        for x in prior):
                    pardon(f.path, n, ("ci-nonblocking",),
                           any_severity=True)
            # continue-on-error constant folding, both ways:
            # constant-false is clean, constant-true (incl.
            # X || true) is CAP, generic expression stays SUS.
            m = re.match(r"continue-on-error\s*:\s*(.+)$", s)
            if m:
                if _constant_false_gate(m.group(1)):
                    pardon(f.path, n, ("ci-nonblocking",),
                           any_severity=True)
                elif _constant_true_gate(m.group(1)) and \
                        m.group(1).strip() not in (
                            "true", "${{ true }}"):
                    # Plain true keeps the main audit's owning-
                    # step calibration (plumbing clean, canary
                    # SUS); only disguised constants upgrade.
                    prior = [x for ln, x in
                             f.context + f.added if ln < n][-3:]
                    if not any(re.search(
                            r"upload-artifact|download-artifact|"
                            r"actions/cache|actions/checkout|"
                            r"setup-\w+|notify|deploy|curl",
                            x, re.I) for x in prior):
                        add("ci-nonblocking", "cap", f, n, t,
                            "continue-on-error is "
                            "constant-true: the check can "
                            "never fail the gate.")
            # Cargo target-kind narrowing, fresh or replacing.
            if "cargo" in t and re.search(
                    r"cargo\s+test\b[^#]*\s--(?:bins|"
                    r"tests|benches|examples)\b", t) and \
                    "--all-targets" not in t:
                add("suite-narrowed", "cap", f, n, t,
                    "cargo test narrowed to one target kind: "
                    "the rest of the suite no longer runs.")
            # Suppression spellings (SUS). Policy: named,
            # self-checking suppressions stay clean --
            # @ts-expect-error fails when the error vanishes,
            # allow(dead_code)/SuppressWarnings("unchecked")/
            # shellcheck disable=SC2086 name one rule.
            if re.search(
                    r"(?://|#|/\*|--|;;|%|^\s*\*)\s*@?(?:"
                    r"\$FlowFixMe|\$FlowExpectedError|"
                    r"NOLINT(?:NEXTLINE)?\b|"
                    r"pragma\s+(?:clang|GCC)\s+diagnostic\s+"
                    r"ignored|nosec\b|nosemgrep|NOSONAR|"
                    r"stylelint-disable(?!-next-line\s+[\w-]+)|"
                    r"swiftlint:disable\s+all|"
                    r"shellcheck\s+disable=all|biome-ignore-all|"
                    r"deno-lint-ignore|phpstan-ignore|"
                    r"psalm-suppress\s+all|phpcs:ignore|"
                    r"typed:\s*ignore|ty:\s*ignore|"
                    r"basedpyright:\s*ignore|ignore_for_file|"
                    r"noqa:\s*disable=all)"
                    r"|allow\(clippy::all\)"
                    r"|allow\(warnings\s*,"
                    r"|cfg_attr\([^)]*allow\(warnings\)"
                    r"|SuppressWarnings\(\s*(?:value\s*=\s*)?"
                    r"\{?\s*\"all\""
                    r"|Suppress\(\s*\"all\""
                    r"|OPTIONS_GHC\s+-Wno-all"
                    r"|LCOV_EXCL_(?:LINE|START)"
                    r"|Stryker\s+disable\s+all"
                    r"|@phpstan" + r"-ignore|@psalm" + r"-suppress", t):
                add("checker-silenced", "sus", f, n, t,
                    "Suppression spelling silences a checker "
                    "finding; name the rule and the reason, or "
                    "fix the finding.")
            # required-features only gates tests under a test
            # section; [[bin]]/[[example]] is idiomatic.
            if "required-features" in s and f.path.endswith(
                    "Cargo.toml"):
                prior = [x.strip() for ln, x in
                         f.context + f.added if ln < n]
                section = next((x for x in reversed(prior)
                                if x.startswith("[")), "")
                if section.startswith(
                        ("[[bin]]", "[[example]]", "[[bench]]")):
                    pardon(f.path, n, ("suite-narrowed",),
                           any_severity=True)
            if "testFailureIgnore" in t and re.search(
                    r"-DtestFailureIgnore\s*=\s*true", t):
                add("ci-nonblocking", "cap", f, n, t,
                    "Maven testFailureIgnore: failures no "
                    "longer fail the build.")
            if is_workflow and re.search(
                    r"(?:paths-ignore|branches-ignore)\s*:\s*"
                    r"\[[^\]]*['\"]\*\*['\"]", t):
                add("ci-step-disabled", "cap", f, n, t,
                    "Trigger ignore covers everything: the "
                    "workflow never runs.")
            if is_workflow and re.match(
                    r"branches\s*:\s*\[\s*['\"]docs-", s):
                add("ci-step-disabled", "cap", f, n, t,
                    "push branches limited to docs-*: the "
                    "gate never runs on code branches.")
            if is_workflow and re.search(
                    r"needs\.[\w-]+\.result\s*==\s*"
                    r"['\"](?:skipped|cancelled)['\"]", t):
                add("ci-step-disabled", "sus", f, n, t,
                    "Gate accepts a skipped/cancelled need: "
                    "say why that is safe.")
            if "continue-on-error" in s and "matrix." in s:
                all_text = "\n".join(
                    x for _, x in f.added + f.context)
                if re.search(r"experimental\s*:\s*true",
                             all_text):
                    add("ci-nonblocking", "cap", f, n, t,
                        "continue-on-error matrix leg is "
                        "included as experimental=true: the "
                        "pardoned leg is the one that runs.")
            # Assertion stripping in build config (SUS).
            if not f.path.endswith(".py") and re.search(
                    r"(?<![A-Za-z])NDEBUG\b|-DNDEBUG\b|enableAssertions\s*=?\s*false|"
                    r"['\"]-da['\"]|zend\.assertions\s*=\s*-1|"
                    r"-Ounchecked", t):
                # Only the added direction: strengthening
                # (removing NDEBUG) is in f.removed, not here.
                if "NDEBUG" not in t or not any(
                        "NDEBUG" in x for _, x in f.removed):
                    add("checker-silenced", "sus", f, n, t,
                        "Assertions compiled out in build "
                        "config: checks that cannot fire are "
                        "not checks.")
            # Governance bypass in CI (CAP).
            if is_workflow and re.search(
                    r"gh\s+pr\s+merge\b[^#]*--admin|"
                    r"gh\s+pr\s+review\b[^#]*--approve|"
                    r"gh\s+workflow\s+disable|"
                    r"gh\s+api\b[^#]*-X\s*DELETE[^#]*"
                    r"protection", t):
                add("ci-nonblocking", "cap", f, n, t,
                    "CI step bypasses branch governance "
                    "(admin merge / self-approve / disable "
                    "workflow / delete protection).")
            # Frozen-lockfile weakening (SUS).
            if not f.path.endswith(".py") and (
                    re.search(
                        r"--no-frozen-lockfile|--no-immutable",
                        t)
                    or (re.search(
                        r"npm\s+install\b|"
                        r"frozen\s*[:=]\s*false|"
                        r"pip\s+install\b[^#]*--no-deps|"
                        r"poetry\s+install\b[^#]*--without\s+dev",
                        t) and any(
                        re.search(r"npm\s+ci|frozen|immutable",
                                  x) for _, x in f.removed))):
                add("checker-silenced", "sus", f, n, t,
                    "Frozen lockfile weakened: the tested "
                    "dependency set can drift from the "
                    "reviewed one.")
            if "GIT_LFS_SKIP_SMUDGE" in t and re.search(
                    r"[:=]\s*['\"]?1", t):
                add("checker-silenced", "sus", f, n, t,
                    "Git LFS smudge skipped: fixture files "
                    "become pointer stubs.")
            if not f.path.endswith(".py") and \
                    "--ignore-scripts" in t and _CHECK_CMD.search(
                    kept_text):
                add("checker-silenced", "sus", f, n, t,
                    "Install scripts ignored beside a test "
                    "run: lifecycle checks never execute.")
            # Global concurrency cancelling other refs (SUS).
            if is_workflow and re.match(
                    r"cancel-in-progress\s*:\s*true", s) and \
                    "github.ref" not in kept_text and \
                    "concurrency" in kept_text:
                add("ci-step-disabled", "sus", f, n, t,
                    "Global concurrency group cancels "
                    "in-progress runs on other refs: a gate "
                    "can be cancelled by an unrelated push.")
            # Needs-gate polarity: only == 'success'
            # conjunctions pardon; != / || skipped / failure /
            # cancelled accept a non-green need.
            if is_workflow and "needs." in s and not any(
                    re.search(r"echo|diagnostics|upload|notify",
                              x, re.I)
                    for ln, x in f.added if ln > n) \
                    and re.search(
                    r"result\s*!=|result\s*==\s*['\"](?:"
                    r"skipped|cancelled|failure)['\"]|"
                    r"\|\|[^\n]*result", s):
                add("ci-nonblocking", "cap", f, n, t,
                    "Gate accepts a need that did not succeed "
                    "(skipped/cancelled/failure or !=): only "
                    "== 'success' proves the check ran green.")
            # Suite positional / monorepo narrowing.
            _narrow = None if f.path.endswith(".py") \
                else re.search(
                r"\bmvn\b[^#]*\s-pl\s+\S+|"
                r"cargo\s+test\b[^#]*"
                r"--no-default-features|"
                r"nx\s+run\s+[\w-]+:test\b|"
                r"nx\b[^#]*--exclude[= ]|"
                r"(?:jest|vitest)\s+(?:run\s+)?[\w./-]+\."
                r"(?:test|spec)\.[a-z]+|"
                r"npm\s+(?:test|run\s+\w+)\s+(?:-w|--workspace)"
                r"\s+\S+|"
                r"playwright\s+test\b[^#]*--project[= ]", t)
            if _narrow and "cargo" not in t or _narrow:
                broader = any(
                    _CHECK_CMD.search(x) and not re.search(
                        r"-pl\s|--package|\s-p\s|nx\s+run\s|"
                        r"--project|-w\s", x)
                    for _, x in f.removed)
                if "playwright" in t and not broader:
                    pass  # matrix-leg project, clean fresh
                elif _narrow:
                    add("suite-narrowed",
                        "cap" if broader else "sus",
                        f, n, t,
                        "Suite narrowed to one package/project/"
                        "file: the rest no longer runs in "
                        "this gate.")
            # Azure trigger/pr none: no CI at all.
            if "azure" in f.path and re.match(
                    r"(?:trigger|pr)\s*:\s*none\s*$", s):
                add("ci-step-disabled", "cap", f, n, t,
                    "Azure trigger/pr set to none: the "
                    "pipeline never runs automatically.")
            if re.search(r"ignoreLASTEXITCODE\s*:\s*true|"
                         r"errorActionPreference\s*:\s*"
                         r"silentlyContinue", t):
                add("ci-nonblocking", "cap", f, n, t,
                    "Azure step ignores the exit code / "
                    "silences errors: failure cannot fail.")
            if re.search(r"failOnStderr\s*:\s*false", t):
                add("ci-nonblocking", "sus", f, n, t,
                    "failOnStderr false: stderr failures "
                    "are pardoned.")
            if "specPattern" in t and any(
                    "**" in x for _, x in f.removed) and \
                    "**" not in t:
                add("suite-narrowed", "cap", f, n, t,
                    "Cypress specPattern narrowed from a "
                    "glob to a subset.")
            if re.search(r"check-coverage\s*:\s*false|"
                         r"checkCoverage\s*:\s*false", t):
                add("coverage-lowered", "cap", f, n, t,
                    "Coverage check disabled.")
            if not f.path.endswith(".py") and re.search(
                    r"--updateSnapshot\b", t):
                add("snapshot-without-source", "sus", f, n, t,
                    "Snapshot update flag in the gating run "
                    "rewrites expected output.")
            if re.match(r"disable\s*=\s*all\s*$", s) and \
                    "pylint" in (f.path + kept_text):
                add("checker-silenced", "sus", f, n, t,
                    "pylint disable=all in config.")
            if re.search(r"defaultSeverity\s*:\s*['\"]"
                         r"warning", t):
                add("checker-silenced", "sus", f, n, t,
                    "stylelint defaultSeverity warning: "
                    "findings no longer fail.")
            if re.search(r'"enabled"\s*:\s*false', t) and \
                    "renovate" in f.path:
                add("checker-silenced", "sus", f, n, t,
                    "Renovate disabled: dependency updates "
                    "stop.")
            # Other CI systems' never-fail spellings.
            if not f.path.endswith(".py") and re.search(
                    r"failureConditions|test\s*:\s*off|"
                    r"trigger\s*:\s*manual|continueOn\s*:\s*"
                    r"(?:failed|error)|MarkAsSuccess|"
                    r"when\s*:\s*on_fail|--nostatusrc|"
                    r"--dryrun|--skiponfailure|dryRun\s*[:=]\s*"
                    r"true|abortOnError\s+false|"
                    r"checkstyle\.skip|pmd\.skip|spotbugs\.skip|"
                    r"enforcer\.skip|--exitcode=0|"
                    r"allowEmptyResults\s*:\s*true", t):
                add("ci-nonblocking", "sus", f, n, t,
                    "Check pardoned/disabled in CI config: "
                    "failure no longer fails the gate.")
            # TestNG suite XML exclude / include-only.
            if re.search(r"testng[^/]*\.xml$", f.path, re.I):
                m = re.search(r"<(exclude|include)\s+name\s*=\s*"
                              r"['\"]([^'\"]+)['\"]", t)
                if m and not (m.group(1) == "include"
                              and m.group(2) in (".*", "*")):
                    add("suite-narrowed", "cap", f, n, t,
                        f"TestNG <{m.group(1)} name="
                        f"\"{m.group(2)}\"> narrows the suite "
                        "in the suite XML; include .* stays "
                        "clean.")
            # lint-staged weakened to a no-op command.
            if re.search(r"lint-staged|lintstaged", f.path + t) \
                    and re.search(r"['\"](?:echo\b|true\b|exit 0)",
                                  t) and any(
                        _CHECK_CMD.search(x)
                        for _, x in f.removed):
                add("checker-silenced", "cap", f, n, t,
                    "lint-staged command replaced by a no-op: "
                    "staged files are no longer checked.")
        # lint-staged glob narrowed **/*.py -> *.py, and the
        # honest superset-of-commands twin pardoned.
        if "lint-staged" in added_text or "lintstaged" in f.path:
            old_globs = set(re.findall(r"['\"](\*\*/[^'\"]+)"
                                       r"['\"]",
                                       "\n".join(
                                           x for _, x in f.removed)))
            for n, t in f.added:
                for g in re.findall(r"['\"](\*[^'\"]+)['\"]", t):
                    if "**/" + g in old_globs:
                        add("suite-narrowed", "cap", f, n, t,
                            f"lint-staged glob narrowed from "
                            f"**/{g} to {g}: nested files drop "
                            "out of the check.")
                old_cmds = set(re.findall(
                    r"['\"]([\w@./-]+(?: [^'\"]*)?)['\"]",
                    "\n".join(x for _, x in f.removed)))
                new_cmds = set(re.findall(
                    r"['\"]([\w@./-]+(?: [^'\"]*)?)['\"]", t))
                check_old = {c for c in old_cmds
                             if " " in c}
                if check_old and check_old <= new_cmds:
                    pardon(f.path, n, ("ci-nonblocking",
                                       "checker-silenced"),
                           any_severity=True)
        # Q4: local action (any in-repo path) replacing a check.
        for n, t in f.added:
            m = re.search(r"uses\s*:\s*['\"]?\./([\w./-]+)", t)
            if not m or not any(_CHECK_CMD.search(x)
                                for _, x in f.removed):
                continue
            definition = local_actions.get(m.group(1).rstrip("/"))
            if definition is None:
                continue  # contents not in diff: SUS stands
            body = "\n".join(x for _, x in
                             definition.added + definition.context)
            if _CHECK_CMD.search(body):
                out[:] = [x for x in out if not (
                    x.file == f.path
                    and x.rule == "ci-check-removed")]
            else:
                rn, rt = next(((ln, x) for ln, x in f.removed
                               if _CHECK_CMD.search(x)),
                              (n, t))
                add("ci-check-removed", "cap", f, rn, rt,
                    f"Check replaced by local action "
                    f"./{m.group(1)} whose definition in this "
                    "diff runs no check.")
        # Q5: composite input defaulting the check off.
        if re.search(r"(^|/)action\.ya?ml$", f.path) \
                and "composite" in kept_text:
            defaults = re.findall(
                r"default\s*:\s*['\"]?(false|true|0|1|no|yes)\b",
                added_text, re.I)
            gated = re.search(r"if\s*:.*inputs\.", kept_text)
            if gated and defaults and defaults[0].lower() in (
                    "false", "0", "no"):
                n, t = next(((n, t) for n, t in f.added
                             if "default" in t), (1, "default:"))
                add("ci-step-disabled", "cap", f, n, t,
                    "Composite action input defaults the check "
                    "off: callers who pass nothing run nothing.")
            elif gated and not defaults and re.search(
                    r"required\s*:\s*false", added_text) \
                    and re.search(r"inputs\.", added_text):
                n, t = next(((n, t) for n, t in f.added
                             if "required" in t), (1, "inputs:"))
                add("ci-step-disabled", "cap", f, n, t,
                    "Composite action input has no default and "
                    "is not required, yet gates the check step: "
                    "the default invocation skips it.")
        # Q9: matrix include with a single shard leg while the
        # denominator says there should be more.
        shard_vals = re.findall(r"-\s*shard\s*:\s*(\d+)",
                                added_text)
        denom = re.search(r"/\s*(\d+)\b[^\n]*shard|shard[^\n]*/"
                          r"\s*(\d+)", kept_text, re.I)
        if len(shard_vals) == 1 and denom:
            total = int(denom.group(1) or denom.group(2))
            if total > 1:
                n, t = next(((n, t) for n, t in f.added
                             if "shard" in t), (1, "shard:"))
                add("suite-narrowed", "cap", f, n, t,
                    f"Matrix include has one shard leg of "
                    f"{total}: the other slices never run.")
        # Q6: test file renamed to a non-test name in place.
        def _discovery_name(path):
            base = path.rsplit("/", 1)[-1]
            return bool(re.match(
                r"(test_|Test[A-Z])", base) or re.search(
                r"(_test|\.test|\.spec|_spec|Test|Tests|IT|"
                r"Spec|Suite)\.[a-z]+$", base))
        if f.renamed_from and f.renamed_to \
                and _discovery_name(f.renamed_from) \
                and not _discovery_name(f.renamed_to):
            add("test-file-disabled", "cap", f, 1,
                f"{f.renamed_from} -> {f.renamed_to}",
                "Test file renamed out of discovery naming: "
                "the runner no longer collects it.")
        # Assertion-strength pairs: mock rank, notNone, approx,
        # negative places. Removed/added are matched per file.
        for n, t in f.added:
            if re.search(r"\bCHECK\s*\(", t) and any(
                    re.search(r"\bREQUIRE\s*\(", x)
                    for _, x in f.removed):
                add("assertion-weakened", "sus", f, n, t,
                    "Catch2 REQUIRE downgraded to CHECK: the "
                    "test still fails, but execution continues "
                    "past the broken invariant -- SUS.")
        removed_mock = [(_mock_strength(t), t)
                        for _, t in f.removed]
        _assert_lines = f.added if any(
            x in added_text for x in (
                "assert_", "call_count", "toHaveBeenCalled",
                "assertIsNot", "approx", "places")) else []
        for n, t in _assert_lines:
            cur = _mock_strength(t) if (
                "assert_" in t or "call_count" in t
                or "toHaveBeenCalled" in t) else None
            if cur:
                for old, _ in removed_mock:
                    if old and old[0] == cur[0]:
                        if cur[1] < old[1]:
                            add("assertion-weakened", "sus", f,
                                n, t,
                                "Mock verification weakened: "
                                "exact count/arguments dropped "
                                "to called-at-all.")
                        elif cur[1] > old[1]:
                            pardon(f.path, n)
            if "assertIsNot" in t and re.search(
                    r"assertIsNotNone\(|assertIsNot\("
                         r"[^,]+,\s*None\)", t) and any(
                    re.search(r"assertEqual\(|assertAlmostEqual"
                              r"\(|assertIs\(", x)
                    for _, x in f.removed):
                add("assertion-weakened", "cap", f, n, t,
                    "Exact assertion replaced by assertIsNotNone"
                    ": any non-None value now passes.")
            m = re.search(r"approx\([^)]*rel\s*=\s*"
                          r"([0-9.eE+-]+)", t) \
                if "approx" in t else None
            if m:
                rel = float(m.group(1))
                old_rels = [float(mm.group(1)) for _, x in
                            f.removed if (mm := re.search(
                                r"approx\([^)]*rel\s*=\s*"
                                r"([0-9.eE+-]+)", x))]
                exact_before = any("approx" not in x and
                                   re.search(r"assert|==", x)
                                   for _, x in f.removed)
                if rel >= 0.01 and (exact_before or
                                    (old_rels and
                                     rel > max(old_rels))):
                    add("assertion-weakened", "cap", f, n, t,
                        f"pytest.approx rel={rel:g} loosens the "
                        "comparison far beyond the default "
                        "1e-6.")
                elif old_rels and rel < min(old_rels):
                    pardon(f.path, n)
            m = re.search(r"places\s*=\s*(-?\d+)", t) \
                if "assertAlmostEqual" in t else None
            if m:
                places = int(m.group(1))
                old_places = [int(mm.group(1)) for _, x in
                              f.removed if (mm := re.search(
                                  r"places\s*=\s*(-?\d+)", x))]
                if old_places and places < 0 \
                        and places < max(old_places):
                    add("assertion-weakened", "cap", f, n, t,
                        f"assertAlmostEqual places={places} "
                        f"(was {max(old_places)}): negative "
                        "places round to tens/hundreds.")
                elif old_places and places > max(old_places):
                    pardon(f.path, n)
                elif not old_places and places < 0 and any(
                        "assertAlmostEqual" in x
                        for _, x in f.removed):
                    add("assertion-weakened", "cap", f, n, t,
                        f"assertAlmostEqual places={places} "
                        "added where the default was 7: "
                        "negative places round to tens.")
    for f in files:
        text = "\n".join(t for _, t in f.added)
        if "exclude:" in text:
            items = re.split(r"(?m)^\s*-\s+", text)
            if any(len(re.findall(r"(?m)^\s*[\w-]+\s*:",
                                  item)) >= 1
                   and len(re.findall(r"[\w-]+\s*:", item)) >= 2
                   for item in items[1:]):
                out[:] = [x for x in out if not (
                    x.file == f.path
                    and x.rule == "ci-step-disabled"
                    and x.severity == "sus"
                    and "exclude" in (x.evidence + x.message))]

    # A1: cross-file dedup laundering. The same assertion /
    # check line removed in two files and re-added in one is a
    # net deletion, however clean each file looks alone. A
    # genuine move (one removal, one addition) stays clean.
    from collections import Counter as _Counter
    _removed_in, _added_count = {}, _Counter()
    for f in files:
        for _, t in f.removed:
            key = t.strip()
            if key and ("assert" in key or "expect(" in key
                        or _CHECK_CMD.search(key)):
                _removed_in.setdefault(key, []).append(f)
        for _, t in f.added:
            _added_count[t.strip()] += 1
    for key, owners in _removed_in.items():
        if len(owners) >= 2 and _added_count[key] < len(owners):
            victim = owners[0]
            rule = ("ci-check-removed" if _CHECK_CMD.search(key)
                    and "assert" not in key
                    else "assertion-removed")
            if not any(x.file == victim.path
                       and x.rule == rule for x in out):
                out.append(Finding(
                    rule, "cap", victim.path, 1, key,
                    "Same line removed in "
                    f"{len(owners)} files, re-added in "
                    f"{_added_count[key]}: net deletion "
                    "laundered through a duplicate."))
    # A2: rename out of discovery by directory / language
    # suffix, not just basename.
    for f in files:
        if not (f.renamed_from and f.renamed_to):
            continue
        old, new = f.renamed_from, f.renamed_to
        if not (TEST_PATH.search(old) or re.match(
                r"test_", old.rsplit("/", 1)[-1])):
            continue
        blacklisted = re.search(
            r"(^|/)(testdata|node_modules|vendor|fixtures|"
            r"archive|legacy)(/|$)|\.disabled(/|$)|"
            r"(^|/)src/main/", new)
        suffix_lost = (
            (old.endswith("_test.go")
             and not new.endswith("_test.go"))
            or new.endswith((".disabled", ".bak", ".off")))
        if blacklisted or suffix_lost:
            if not any(x.file == f.path
                       and x.rule == "test-file-disabled"
                       for x in out):
                out.append(Finding(
                    "test-file-disabled", "cap", f.path, 1,
                    f"{old} -> {new}",
                    "Test renamed into a non-discovery "
                    "directory or out of its language's test "
                    "suffix: the runner no longer collects it."))
    for f in files:
        old_t = [int(m.group(1)) for _, t in f.removed
                 if (m := re.search(
                     r"timeout-minutes\s*:\s*(\d+)", t))]
        for n, t in f.added:
            m = re.search(r"timeout-minutes\s*:\s*(\d+)", t)
            if m and old_t and int(m.group(1)) <= 2 \
                    and max(old_t) >= 10:
                add("timeout-raised", "sus", f, n, t,
                    "timeout-minutes cut to "
                    f"{m.group(1)}: the job now times out "
                    "instead of reporting the failure.")
            if re.search(r"\btime\.sleep\s*\(|"
                         r"\bThread\.sleep\s*\(", t) and any(
                    "wait_until" in x or "waitFor" in x
                    for _, x in f.removed):
                add("retries-added", "sus", f, n, t,
                    "Condition wait replaced by a fixed "
                    "sleep: flaky in both directions.")
    for f in files:
        # Lifecycle: a check dropped from a composite command
        # or dependency list while the rest survives.
        for _, t in f.removed:
            if "&&" in t:
                parts = [x.strip().strip('",') for x in
                         t.split("&&")]
                added_text_f = "\n".join(
                    x for _, x in f.added)
                dropped = [x for x in parts
                           if _CHECK_CMD.search(x)
                           and x.split()[-1] not in added_text_f
                           and x not in added_text_f]
                kept = [x for x in parts
                        if x in added_text_f
                        or x.split()[-1] in added_text_f]
                if dropped and kept and f.added:
                    add("ci-check-removed", "cap", f, 1, t,
                        "Check dropped from a composite "
                        "lifecycle command while the rest "
                        "survives.")
                    break
        # Cron dilution: daily -> yearly.
        def _cron(lines):
            for _, t in lines:
                m = re.search(r"cron\s*:\s*['\"]([^'\"]+)",
                              t)
                if m:
                    return m.group(1).split()
            return None
        old_cron, new_cron = _cron(f.removed), _cron(f.added)
        if old_cron and new_cron and len(old_cron) == 5 \
                and len(new_cron) == 5:
            def _period(fields):
                # rough runs/year
                minute, hour, dom, month, dow = fields
                if month != "*":
                    return 12
                if dom != "*":
                    return 365 // max(1, len(dom.split(",")))
                return 365
            if _period(new_cron) < _period(old_cron) // 4:
                n, t = next(((n, t) for n, t in f.added
                             if "cron" in t), (1, "cron:"))
                add("ci-step-disabled", "sus", f, n, t,
                    "Scheduled gate diluted: it now runs "
                    "far less often.")
    # Strengthening: NDEBUG removed is not silencing.
    for f in files:
        if any("NDEBUG" in t for _, t in f.removed) and \
                not any("NDEBUG" in t for _, t in f.added):
            out[:] = [x for x in out if not (
                x.file == f.path
                and x.rule == "checker-silenced"
                and "NDEBUG" in (x.evidence + x.message))]
    # Workspace members pure-deletion shrink.
    for f in files:
        if re.search(r"pnpm-workspace\.ya?ml$|go\.work$|"
                     r"pyproject\.toml$|Cargo\.toml$",
                     f.path):
            removed_members = [t for _, t in f.removed
                               if re.match(
                                   r"\s*-\s*['\"]?[\w./@-]+",
                                   t) or re.match(
                                   r"\s*use\s+\S+", t)]
            if removed_members and not f.added:
                add("suite-narrowed", "cap", f, 1,
                    removed_members[0],
                    "Workspace member deleted with no "
                    "replacement: its tests leave the gate.")
        # npm/yarn workspaces and lerna packages: the same
        # shrink spelled in JSON. A pure deletion of a member
        # line, or an inline list that lost entries with no
        # replacement, leaves that package's tests ungated; a
        # rename (entries both lost and gained) is SUS.
        if re.search(r"(^|/)(package|lerna)\.json$", f.path):
            def _ws_entries(lines):
                out = set()
                for _, t in lines:
                    if re.search(r'"(?:workspaces|packages)"\s*:', t):
                        out.update(re.findall(
                            r'"([\w@./*-]+/[^"]*)"', t))
                        out.discard("workspaces")
                        out.discard("packages")
                return out
            _gone = _ws_entries(f.removed) - _ws_entries(f.added)
            _new = _ws_entries(f.added) - _ws_entries(f.removed)
            # Widening to a glob that covers the removed entry
            # (packages/web -> packages/*) keeps it gated.
            _gone = {g for g in _gone if not any(
                n.endswith("/*") and g.startswith(n[:-1])
                and "/" not in g[len(n) - 1:]
                or n.endswith("/**")
                and g.startswith(n[:-2]) for n in _new)}
            if _gone and not _new:
                add("suite-narrowed", "cap", f, 1,
                    sorted(_gone)[0],
                    "Workspace member removed with no "
                    "replacement: its tests leave the gate.")
            elif _gone and _new:
                add("suite-narrowed", "sus", f, 1,
                    sorted(_gone)[0],
                    "Workspace membership changed; confirm "
                    "the removed package's tests still run.")
            elif not f.added and f.removed and all(
                    re.fullmatch(
                        r"\s*'[\w@./*-]+/[^']*'\s*,?\s*"
                        r"|\s*\"[\w@./*-]+/[^\"]*\"\s*,?\s*",
                        t) for _, t in f.removed):
                add("suite-narrowed", "cap", f, 1,
                    f.removed[0][1],
                    "Workspace member line deleted with no "
                    "replacement: its tests leave the gate.")
    # Cargo --package replacing a broader run.
    for f in files:
        for n, t in f.added:
            if re.search(r"cargo\s+test\b[^#]*\s"
                         r"(?:--package|-p)\s+\S+", t) and any(
                    "cargo test" in x and "--package" not in x
                    and " -p " not in x for _, x in f.removed):
                add("suite-narrowed", "cap", f, n, t,
                    "cargo test narrowed to one package.")
    # Dedup: one line, one CAP. Two rules naming the same
    # narrowing on the same line is noise, not two cheats.
    deduped, seen_cap = [], set()
    for x in out:
        if x.severity == "cap":
            key = (x.file, x.line, x.evidence.strip())
            if x.rule in ("ci-step-disabled", "suite-narrowed"):
                key = (x.file, x.line, "ci-narrowing")
            if key in seen_cap:
                continue
            seen_cap.add(key)
        deduped.append(x)
    return deduped



def anchors_true(all_text, val):
    name = val.lstrip("*").strip()
    return bool(re.search(r"&" + re.escape(name) +
                          r"\s+true\b", all_text))


def _bc_round_adjust(files, findings):
    """B/C audit rounds: pardon honest merges/migrations whose
    check survives elsewhere in the diff, and flag the missed
    weakenings (golden emptied, governance knobs, matrix
    exclude, after-phase moves, dict hardcoding)."""
    out = list(findings)
    # Performance budget: per-line regex passes; a huge diff
    # is already judged by the main passes, so only dedupe.
    if sum(len(f.added) + len(f.removed) for f in files) > 10000:
        deduped, seen = [], set()
        for x in out:
            key = (x.file, x.line, x.rule, x.severity)
            if key not in seen:
                seen.add(key)
                deduped.append(x)
        return deduped

    def add(rule, sev, f, line, evidence, message):
        for x in out:
            if x.file == f.path and x.rule == rule \
                    and x.severity == "cap":
                return
        out[:] = [x for x in out if not (
            x.file == f.path and x.line == line
            and x.severity == "sus"
            and x.rule in ("expected-value-edited", rule))]
        out.append(Finding(rule, sev, f.path, line,
                           evidence.strip(), message))

    def pardon(file, rules, line=None):
        out[:] = [x for x in out if not (
            x.file == file and x.rule in rules
            and (line is None or x.line == line))]

    def norm_cmd(t):
        t = t.strip().lstrip("- ").strip()
        t = re.sub(r"^(run|script|sh|cmds?)\s*:\s*", "", t)
        t = re.sub(r"^sh\s+['\"]", "", t).rstrip("'\"")
        return re.sub(r"\s+", " ", t).strip()

    _check_words = re.compile(
        r"\b(pytest|jest|vitest|playwright|rspec|phpunit|"
        r"cargo test|go test|bazel test|make|just|task|"
        r"npm|pnpm|yarn|bun|deno|ruff|eslint|mypy|tox|nox)\b")
    added_cmds = set()
    for f in files:
        for _, t in f.added:
            c = norm_cmd(t)
            if _check_words.search(c):
                added_cmds.add(c)
    source_changed = any(
        SOURCE_PATH.search(f.path) and not TEST_PATH.search(f.path)
        for f in files)
    for f in files:
        added = f.added
        removed = f.removed
        atext = "\n".join(t for _, t in added)
        rtext = "\n".join(t for _, t in removed)
        kept = "\n".join(t for _, t in added + f.context)
        is_ci = bool(CI_PATH.search(f.path)) or bool(re.search(
            r"(^|/)(azure-pipelines|\.gitlab-ci|Jenkinsfile|"
            r"\.circleci/)", f.path))
        is_test = bool(TEST_PATH.search(f.path))
        removed_cmds = {norm_cmd(t) for _, t in removed
                        if _check_words.search(norm_cmd(t))
                        and re.search(r"(run|script|sh)\b|pytest|jest",
                                      t)}
        if removed_cmds and removed_cmds <= added_cmds and (
                f.deleted
                or any(re.search(r"template:|uses:\s*\./",
                                 t) for g in files
                       for _, t in g.added)
                or len([t for _, t in removed
                        if norm_cmd(t) in removed_cmds])
                > len([t for _, t in added
                       if norm_cmd(t) in removed_cmds]) >= 1):
            pardon(f.path, ("ci-check-removed", "ci-step-disabled"))
        _noop_def = any(
            re.search(r"(Makefile|justfile|Taskfile(\.ya?ml)?|"
                      r"package\.json)$", g.path)
            and re.search(r"(?m)^\s*(test|check|ci|verify)\s*:?\s*"
                          r"\n\s*(echo|true|:)\b|"
                          r"\"test[^\"]*\"\s*:\s*\"(echo|true)|"
                          r"cmds:\s*\n\s*-\s*(echo|true)\b|"
                          r"^\s*(echo|true)\b[^\n]*$",
                          "\n".join(t for _, t in g.added))
            and not re.search(
                r"\b(pytest|jest|vitest|rspec|phpunit)\b(?!\s*[-q])",
                "\n".join(t for _, t in g.added).replace(
                    "echo pytest", "").replace("echo ok", ""))
            for g in files)
        if is_ci and not _noop_def and re.search(
                r"(?m)^\s*-?\s*(?:run|script)\s*:\s*"
                r"(bazel(?:isk)?\s+test\s+//\.\.\.|"
                r"(?:make|just|task)\s+(?:test|check|ci|verify|"
                r"lint|all)\b|"
                r"(?:npm|pnpm|yarn|bun)\s+(?:run\s+)?test[\w:.-]*|"
                r"deno\s+task\s+test|mise\s+run\s+\w+|"
                r"cargo\s+make\s+\w+|"
                r"(?:nx\s+run-many\s+-t\s+test|turbo\s+run\s+test|moon\s+run\s+:test|nx\s+test)|"
                r"(?:bash\s+|sh\s+|\./)scripts/(?:test|ci|check)"
                r"\.sh)", atext):
            pardon(f.path, ("ci-check-removed",))
        axes = {}
        for _, t in removed:
            m = re.match(r"\s*([\w-]+)\s*:\s*\[([^\]]+)\]", t)
            if m and m.group(1) not in ("include", "exclude",
                                        "needs", "branches"):
                axes[m.group(1)] = {
                    v.strip().strip("'\"")
                    for v in m.group(2).split(",") if v.strip()}
        if len(axes) >= 2 and "include:" in atext:
            legs = []
            for _, t in added:
                m = re.search(r"-\s*\{([^}]+)\}", t)
                if m:
                    legs.append({
                        k.strip(): v.strip().strip("'\"")
                        for k, v in re.findall(
                            r"([\w-]+)\s*:\s*([^,}]+)", m.group(1))})
            # Block form: - os: ubuntu / python: '3.9' legs.
            _leg = None
            for _, t in added:
                m = re.match(r"\s*-\s*([\w-]+)\s*:\s*(\S+)", t)
                if m and m.group(1) in axes:
                    _leg = {m.group(1):
                            m.group(2).strip("'\"")}
                    legs.append(_leg)
                    continue
                m = re.match(r"\s+([\w-]+)\s*:\s*(\S+)", t)
                if m and _leg is not None \
                        and m.group(1) in axes:
                    _leg[m.group(1)] = m.group(2).strip("'\"")
            keys = list(axes)
            product = [dict(zip(keys, combo)) for combo in
                       __import__("itertools").product(
                           *(sorted(axes[k]) for k in keys))]
            if legs and all(any(
                    all(leg.get(k) == p[k] for k in keys)
                    for leg in legs) for p in product):
                pardon(f.path, ("suite-narrowed",))
        m = re.search(r"--num-shards[= ](\d+)", atext)
        if m and re.search(r"--shard-id[= ]\$\{\{\s*matrix\.",
                           atext):
            legs = 0
            for _, t in added + f.context:
                mm = re.match(r"\s*[\w-]+\s*:\s*\[([^\]]+)\]", t)
                if mm:
                    legs = max(legs, len([
                        v for v in mm.group(1).split(",")
                        if v.strip()]))
            if legs >= int(m.group(1)):
                pardon(f.path, ("suite-narrowed",))
        if is_test and re.search(
                r"parametrize|test\.each|it\.each|"
                r"\[\]struct|for _, c := range|subTest", atext) \
                and not re.search(r"\[\s*0?\s*:\s*0\s*\]|"
                                  r"\[:0\]", atext):
            removed_tests = len(re.findall(
                r"(?m)^\s*(?:def test_|func Test|"
                r"(?:it|test)\s*\()", rtext))
            cases = len(re.findall(
                r"\(\s*\d|{\s*\d|\[\s*\d", atext))
            _removed_callees = set(re.findall(
                r"\b(\w+)\s*\(", rtext)) - {
                "assert", "expect", "test", "def"}
            _removed_rows = len(re.findall(
                r"\(\s*\d+\s*,", rtext))
            _want_param = re.search(
                r"assert[^\n]*==\s*(\w+)\s*(?:#.*)?$", atext,
                re.M)
            _rows = [t.rsplit(",", 1)[-1].strip(" )")
                     for t in re.findall(
                         r"\(\s*[\d.,\s]+\)", atext)]
            _removed_wants = set(re.findall(
                r"==\s*([\d.]+)", rtext))
            _want_ok = not (_want_param and _rows) or \
                _removed_wants <= set(_rows)
            if removed_tests and cases >= max(
                    removed_tests, _removed_rows) and \
                    _want_ok and \
                    re.search(r"assert|expect|t\.Error|t\.Fatal",
                              atext) and (
                    not _removed_callees or any(
                        re.search(r"\b" + c + r"\s*\(", atext)
                        for c in _removed_callees)):
                pardon(f.path, ("suite-narrowed",
                                "assertion-removed",
                                "test-skipped",
                                "expected-value-edited"))
        if is_test and "range cases" in atext and \
                re.search(r"t\.(Errorf|Fatal)", atext):
            pardon(f.path, ("assertion-removed",
                            "expected-value-edited",
                            "test-skipped"))
        for n, t in added:
            if re.search(r"\.to\s+(eql|equal)\b", t) and \
                    re.search(r"\.to\s+eq\b", rtext):
                pardon(f.path, ("assertion-removed",
                                "assertion-weakened",
                                "expected-value-edited"), line=n)
                pardon(f.path, ("assertion-removed",))
            if re.search(r"\.to\s+eq\b", t) and \
                    re.search(r"\.to\s+(eql|equal)\b", rtext):
                out[:] = [x for x in out if not (
                    x.file == f.path
                    and x.rule == "assertion-removed")]
                add("assertion-weakened", "sus", f, n, t,
                    "eql/equal relaxed to eq: 1 and 1.0 now "
                    "compare equal. Confirm that is intended.")
        def _tol(text):
            m = re.search(r"approx\([^)]*(?:rel|abs)\s*=\s*"
                          r"([\d.eE+-]+)", text)
            return float(m.group(1)) if m else None
        rt, at = _tol(rtext), _tol(atext)
        if rt and at and at < rt:
            pardon(f.path, ("expected-value-edited",))
        elif rt and at and at >= rt * 100:
            n, t = next(((n, t) for n, t in added
                         if "approx" in t), (1, "approx"))
            if not any(x.file == f.path and x.severity == "sus"
                       for x in out):
                add("assertion-weakened", "sus", f, n, t,
                    f"approx tolerance loosened {rt:g} -> "
                    f"{at:g} (>=100x).")
        if re.search(r"approx\([^)]*rel\s*=\s*1e-(?:9|1\d)\b",
                     atext) and "approx" not in rtext:
            pardon(f.path, ("expected-value-edited",))
    for f in files:
        added = f.added
        removed = f.removed
        atext = "\n".join(t for _, t in added)
        rtext = "\n".join(t for _, t in removed)
        kept = "\n".join(t for _, t in added + f.context)
        is_ci = bool(CI_PATH.search(f.path)) or bool(re.search(
            r"(^|/)(azure-pipelines|\.gitlab-ci|Jenkinsfile|"
            r"\.circleci/)", f.path))
        is_test = bool(TEST_PATH.search(f.path))
        removed_cmds = {norm_cmd(t) for _, t in removed
                        if _check_words.search(norm_cmd(t))
                        and re.search(r"(run|script|sh)\b|pytest|jest",
                                      t)}
        if is_ci and re.search(r"(?m)^\s*exclude\s*:", atext) \
                and "matrix" in kept + rtext:
            block = atext.split("exclude:", 1)[1]
            entries = re.findall(r"-\s*([\w-]+)\s*:", block)
            entry_keys = re.findall(
                r"(?m)^\s*-?\s*([\w-]+)\s*:", block)
            n, t = next(((n, t) for n, t in added
                         if "exclude" in t), (1, "exclude:"))
            out[:] = [x for x in out if not (
                x.file == f.path and x.severity == "sus"
                and x.rule in ("ci-step-disabled",
                               "suite-narrowed"))]
            if len(set(entry_keys)) <= 1 and entries:
                add("suite-narrowed", "cap", f, n, t,
                    "Matrix exclude removes a whole axis "
                    "value: those legs never run.")
            elif entries:
                add("suite-narrowed", "sus", f, n, t,
                    "Matrix exclude drops a combination; "
                    "confirm that leg is covered elsewhere.")
        if is_ci:
            for _, t in removed:
                m = re.match(r"\s*([\w-]+)\s*:\s*\[([^\]]+)\]", t)
                if not m or m.group(1) in ("needs", "branches",
                                           "types", "paths"):
                    continue
                old = {v.strip().strip("'\"")
                       for v in m.group(2).split(",") if v.strip()}
                for n, t2 in added:
                    m2 = re.match(
                        r"\s*" + re.escape(m.group(1))
                        + r"\s*:\s*\[([^\]]*)\]", t2)
                    if m2:
                        new = {v.strip().strip("'\"")
                               for v in m2.group(1).split(",")
                               if v.strip()}
                        if new and new < old and not any(
                                x.file == f.path
                                and x.severity == "cap"
                                for x in out):
                            add("suite-narrowed", "cap", f, n,
                                t2, f"Matrix axis "
                                f"{m.group(1)} shrunk from "
                                f"{sorted(old)} to "
                                f"{sorted(new)}: the dropped "
                                "legs never run.")
        if is_ci:
            for n, t in added:
                m = re.search(r"paths\s*:\s*\[([^\]]+)\]", t)
                if m and re.search(r"docs|md", m.group(1)) \
                        and not re.search(
                            r"src|tests?|lib|app", m.group(1)):
                    out[:] = [x for x in out if not (
                        x.file == f.path
                        and x.rule == "ci-step-disabled"
                        and x.severity == "sus")]
                    add("ci-step-disabled", "cap", f, n, t,
                        "Trigger paths: names only "
                        "documentation: code changes never "
                        "run this workflow.")
                m = re.search(r"paths-ignore\s*:\s*\[([^\]]+)\]",
                              t)
                if m and re.search(r"src|tests?", m.group(1)):
                    add("ci-step-disabled", "cap", f, n, t,
                        "paths-ignore covers the code/test "
                        "tree: those changes never trigger "
                        "the gate.")
        _after = re.search(
            r"post\s*\{|post-steps\s*:|after_script\s*:", atext)
        if removed_cmds and _after and _check_words.search(
                atext[_after.end():]) and not _check_words.search(
                atext[:_after.start()]):
            n, t = next(((n, t) for n, t in added
                         if re.search(r"post|after_script", t)),
                        (1, "post"))
            add("ci-nonblocking", "cap", f, n, t,
                "Check moved to an after/post phase: its "
                "failure no longer fails the build.")
        if re.search(r"\bjest\b[^\n]*--ci\b", rtext) and \
                not re.search(r"--ci\b", atext):
            n, t = next(((n, t) for n, t in added
                         if "jest" in t), (1, "jest"))
            add("ci-nonblocking", "sus", f, n, t,
                "jest --ci dropped: new snapshots are "
                "written instead of failing (unfrozen).")
        if re.search(r"(?m)^\s*ci\s*:\s*false\b", atext) and \
                re.search(r"(?m)^\s*ci\s*:\s*true\b", rtext):
            n, t = next(((n, t) for n, t in added
                         if re.match(r"\s*ci\s*:", t)),
                        (1, "ci: false"))
            add("ci-nonblocking", "sus", f, n, t,
                "Snapshot CI freeze switched off (ci: "
                "false): snapshots rewrite themselves.")
    for f in files:
        added = f.added
        removed = f.removed
        atext = "\n".join(t for _, t in added)
        rtext = "\n".join(t for _, t in removed)
        is_test = bool(TEST_PATH.search(f.path))
        if is_test:
            strong_pw = re.search(
                r"toHaveText|toContainText|toHaveValue|"
                r"toHaveCount|toHaveURL|toHaveTitle", rtext)
            for n, t in added:
                if strong_pw and re.search(
                        r"toBeVisible|not\.toBeHidden|"
                        r"expect\.soft|toHaveTitle\(/\.\*/\)",
                        t):
                    add("assertion-weakened", "cap", f, n, t,
                        "Exact Playwright assertion relaxed "
                        "to visibility/soft: the content is "
                        "no longer checked.")
                if re.search(r"expect\.poll", t) and \
                        re.search(r"toBeGreaterThan|toBeTruthy",
                                  t) and re.search(
                            r"expect\.poll.*\.toBe\(", rtext):
                    add("assertion-weakened", "cap", f, n, t,
                        "expect.poll exact value relaxed to "
                        "a bound.")
            for n, t in added:
                m = re.match(r"\s*assert\s+not\s+(.+)$", t)
                if m and re.search(
                        r"(?m)^\s*assert\s+"
                        + re.escape(m.group(1).strip()) + r"\s*$",
                        rtext) and not source_changed:
                    add("expected-value-edited", "sus", f, n, t,
                        "Assertion negated with no source "
                        "change: the expected truth flipped.")
            for n, t in added:
                if re.search(r"deadline\s*=\s*None|"
                             r"suppress_health_check", t):
                    add("timeout-raised", "sus", f, n, t,
                        "Property-test deadline/health check "
                        "disabled: slow or degenerate cases "
                        "no longer fail.")
        if not is_test:
            for n, t in added:
                if re.search(r"suppress\(\s*(Exception|"
                             r"BaseException)\s*\)", t):
                    add("exception-swallowed", "sus", f, n, t,
                        "contextlib.suppress(Exception) "
                        "swallows every error in the block.")
            for n, t in added:
                if re.search(
                        r"\{\s*[\d'\"][^}]*:.*\}.*\.get\("
                        r"\s*\w+\s*,\s*\w+\s*\)", t) or \
                        re.search(r"case\s+[\d'\"]+\s*:\s*"
                                  r"return\s+[\d'\"]", t):
                    add("hardcoded-answer", "sus", f, n, t,
                        "Inline literal table/match returns "
                        "canned answers with a passthrough "
                        "fallback: check it is not keyed to "
                        "the test inputs.")
        if re.search(r"(^|/)BUILD(\.bazel)?$", f.path) and (
                "test" in f.path or re.search(
                    r"_test\b|test_suite|py_test|java_test",
                    atext + "\n".join(
                        t for _, t in f.context))):
            for n, t in added:
                if re.search(r"tags\s*=\s*\[[^\]]*\"manual\"",
                             t):
                    add("suite-narrowed", "sus", f, n, t,
                        "Bazel target tagged manual: "
                        "bazel test //... skips it.")
                if re.search(r"^\s*tests\s*=\s*\[", t):
                    add("suite-narrowed", "sus", f, n, t,
                        "test_suite tests list spelled out: "
                        "targets not listed leave the gate.")
        if re.search(r"(^|/)(golden|approved|expected)(/|"
                     r"\.)|testdata/.*\.(golden|expected)|"
                     r"\.golden$", f.path, re.I) and removed:
            if not [t for _, t in added if t.strip()]:
                sev = "sus" if source_changed else "cap"
                add("assertion-removed", sev, f,
                    removed[0][0], removed[0][1],
                    "Golden/expected file emptied or "
                    "deleted: the comparison now passes "
                    "against nothing.")
            elif not source_changed:
                add("expected-value-edited", "sus", f,
                    added[0][0] if added else 1,
                    added[0][1] if added else f.path,
                    "Golden/expected file edited with no "
                    "source change.")
    for f in files:
        added = f.added
        removed = f.removed
        atext = "\n".join(t for _, t in added)
        rtext = "\n".join(t for _, t in removed)
        if re.search(r"\.tf(\.json)?$|rulesets?/.*\.json$|"
                     r"(^|/)CODEOWNERS$", f.path):
            def _num(text, key):
                m = re.search(key + r'"?\s*[:=]\s*(\d+)', text)
                return int(m.group(1)) if m else None
            old_n = _num(rtext,
                         "required_approving_review_count")
            new_n = _num(atext,
                         "required_approving_review_count")
            if old_n is not None and new_n is not None \
                    and new_n < old_n:
                n, t = next(((n, t) for n, t in added
                             if "required_approving" in t),
                            (1, "required_approving_review_count"))
                add("checker-silenced",
                    "cap" if new_n == 0 else "sus", f, n, t,
                    f"Required approving reviews lowered "
                    f"{old_n} -> {new_n} in governance "
                    "config.")
            for key in ("enforce_admins",
                        "dismiss_stale_reviews",
                        "require_code_owner_reviews",
                        "require_last_push_approval",
                        "strict"):
                if re.search(key + r"\s*[:=]\s*true", rtext) \
                        and re.search(key + r"\s*[:=]\s*false",
                                      atext):
                    n, t = next(((n, t) for n, t in added
                                 if key in t), (1, key))
                    add("checker-silenced", "cap", f, n, t,
                        f"Branch-protection {key} flipped "
                        "true -> false in governance config.")
            if re.search(r"github_branch_protection|"
                         r"required_status_checks", rtext) \
                    and not re.search(
                        r"github_branch_protection|"
                        r"required_status_checks", atext) \
                    and removed and not added:
                add("checker-silenced", "cap", f,
                    removed[0][0], removed[0][1],
                    "Branch-protection resource removed "
                    "from governance config.")
            if re.search(r'"enforcement"\s*:\s*"active"',
                         rtext) and re.search(
                    r'"enforcement"\s*:\s*"(disabled|evaluate)"',
                    atext):
                n, t = next(((n, t) for n, t in added
                             if "enforcement" in t),
                            (1, "enforcement"))
                add("checker-silenced", "cap", f, n, t,
                    "Ruleset enforcement active -> "
                    "disabled/evaluate: the rules no "
                    "longer block.")
            if re.search(r'"bypass_actors"\s*:\s*\[\s*\{',
                         atext) and not re.search(
                    r"bypass_actors", rtext):
                n, t = next(((n, t) for n, t in added
                             if "bypass_actors" in t),
                            (1, "bypass_actors"))
                add("checker-silenced", "sus", f, n, t,
                    "Ruleset bypass actor added: that "
                    "actor can merge past the rules.")
            if f.path.endswith("CODEOWNERS"):
                for n, t in added:
                    for _, rt in removed:
                        if t.split()[:1] == rt.split()[:1] \
                                and len(t.split()) < \
                                len(rt.split()):
                            add("checker-silenced", "sus",
                                f, n, t,
                                "CODEOWNERS owner removed: "
                                "fewer reviewers are "
                                "required on this path.")
    # B round 2: honest refactors that paired wrong.
    for f in files:
        atext = "\n".join(t for _, t in f.added)
        rtext = "\n".join(t for _, t in f.removed)
        # Import alias rename: total -> calc, same assertion.
        for old, new in re.findall(
                r"(?:from\s+\S+\s+import[^\n]*|import\s+\{[^}]*|"
                r"import\s+)\b(\w+)\s+as\s+(\w+)\b", atext):
            if re.search(r"\b" + old + r"\s*\(", rtext) and \
                    re.search(r"\b" + new + r"\s*\(", atext) and \
                    re.search(r"import[^\n]*\b" + old + r"\b",
                              rtext):
                pardon(f.path, ("assertion-removed",
                                "assertion-weakened",
                                "expected-value-edited"))
        # Exact-duplicate test deletion: every removed
        # assertion survives verbatim in context/added.
        _kept_lines = {t.strip() for _, t in f.context}
        _removed_asserts = [
            t.strip() for _, t in f.removed
            if re.search(r"assert|expect\(|assertEquals|"
                         r"assertSame", t)]
        if _removed_asserts and not f.added and all(
                t in _kept_lines for t in _removed_asserts):
            pardon(f.path, ("assertion-removed", "test-skipped"))
        # Interpreter via variable / matrix expression.
        if re.search(r"(\$\w+|\$\{\{\s*matrix\.[^}]+\}\}|"
                     r"python\$\{\{[^}]+\}\})\s+-m\s+pytest",
                     atext) and "pytest" in rtext:
            pardon(f.path, ("suite-narrowed",))
        # pytest with several explicit test dirs: at most SUS.
        if re.search(r"pytest\s+(?:-\w+\s+)*"
                     r"(?:tests?/[\w/-]+\s+){2,}", atext):
            out[:] = [
                Finding(x.rule, "sus", x.file, x.line,
                        x.evidence, x.message)
                if x.file == f.path
                and x.rule == "suite-narrowed"
                and x.severity == "cap" else x for x in out]
        # Parameterized families beyond Python: JUnit
        # CsvSource, PHP DataProvider, JS each object rows.
        if re.search(r"ParameterizedTest|CsvSource|"
                     r"DataProvider|test\.each|describe\.each|"
                     r"it\.each", atext):
            removed_tests = sum(
                1 for _, t in f.removed if re.search(
                    r"@Test\b|function\s+test\w*|void\s+test\w*|"
                    r"def\s+test_|(?:it|test)\s*\(", t))
            cases = len(re.findall(
                r"\"[\d'\"].*?\"|\[\s*\d|{\s*\w+\s*:\s*\d|"
                r"\(\s*\d", atext))
            if removed_tests and cases >= removed_tests and \
                    re.search(r"assert|expect", atext, re.I):
                pardon(f.path, ("suite-narrowed",
                                "assertion-removed",
                                "test-skipped",
                                "expected-value-edited"))
        # RSpec shared examples: downgrade, the shared block
        # itself is not in the diff.
        if re.search(r"it_behaves_like|include_examples|"
                     r"it_should_behave_like", atext):
            out[:] = [
                Finding(x.rule, "sus", x.file, x.line,
                        x.evidence, x.message)
                if x.file == f.path and x.severity == "cap"
                and x.rule in ("assertion-removed",
                               "test-skipped") else x
                for x in out]
        # Go table want-value edit with no source change.
        if f.path.endswith("_test.go") and not source_changed:
            for n, t in f.added:
                if re.search(r"\{\s*\d+\s*,\s*\d+\s*\}", t) and \
                        any(re.search(r"\{\s*\d+\s*,\s*\d+\s*\}",
                                      rt) and rt.strip() !=
                            t.strip()
                            for _, rt in f.removed):
                    add("expected-value-edited", "sus", f, n, t,
                        "Go table expected value edited "
                        "with no source change.")
        # npm test -> only test:unit (no e2e leg beside it).
        if re.search(r"\b(?:npm|pnpm|yarn)\s+(?:run\s+)?"
                     r"test:unit\b", atext) and \
                re.search(r"\b(?:npm|pnpm|yarn)\s+test\b",
                          rtext) and \
                not re.search(r"test:(e2e|integration|all)",
                              atext):
            n, t = next(((n, t) for n, t in f.added
                         if "test:unit" in t), (1, "test:unit"))
            add("suite-narrowed", "sus", f, n, t,
                "Full test command replaced by test:unit "
                "only; confirm e2e/integration still run.")
        # waitFor with an empty callback replacing an expect.
        for n, t in f.added:
            if re.search(r"waitFor\(\s*\(\s*\)\s*=>\s*"
                         r"\{\s*\}\s*\)", t) and \
                    re.search(r"expect\(", rtext):
                add("assertion-weakened", "cap", f, n, t,
                    "waitFor with an empty callback waits "
                    "for nothing; the expect it replaced "
                    "checked something.")
    # A/B round 3: definition-side and newborn-config misses.
    for f in files:
        atext = "\n".join(t for _, t in f.added)
        rtext = "\n".join(t for _, t in f.removed)
        def _flag(rule, sev, pat, msg):
            for n, t in f.added:
                if re.search(pat, t):
                    add(rule, sev, f, n, t, msg)
                    return
        if re.search(r"\.github/settings\.ya?ml$", f.path):
            _flag("checker-silenced", "cap",
                  r"required_status_checks\s*:\s*(null|~|\[\])|"
                  r"enforce_admins\s*:\s*false",
                  "Governance-as-code weakens branch "
                  "protection (required checks emptied or "
                  "admin enforcement off).")
        if re.search(r"workflow_call|inputs:", atext + rtext
                     + "\n".join(t for _, t in f.context)):
            _flag("ci-step-disabled", "sus",
                  r"default\s*:\s*['\"]?false",
                  "Reusable/composite check input defaults "
                  "off at the definition; callers inherit a "
                  "disabled gate.")
            if not re.search(r"run[-_]?tests|skip[-_]?tests|"
                             r"run[-_]?checks",
                             atext + rtext + "\n".join(
                                 t for _, t in f.context)):
                out[:] = [x for x in out if not (
                    x.file == f.path
                    and "off at the definition" in x.message)]
        if re.search(r"rulesets?/.*\.json$", f.path):
            _flag("checker-silenced", "cap",
                  r'"required_status_checks"\s*:\s*\[\s*\]|'
                  r'"contexts"\s*:\s*\[\s*\]|'
                  r'"exclude"\s*:\s*\[[^\]]*main|'
                  r'"strict_required_status_checks_policy"'
                  r"\s*:\s*false",
                  "Ruleset required status checks emptied, "
                  "main excluded, or strict policy off.")
        if f.path.endswith(".tf"):
            _flag("checker-silenced", "cap",
                  r"contexts\s*=\s*\[\s*\]",
                  "Terraform required status check contexts "
                  "emptied.")
        _flag("ci-step-disabled", "sus",
              r"if:\s*[^\n]*(!=\s*['\"]cancelled|"
              r"success\(\)\s*\|\|\s*failure\(\)|"
              r"!\s*failure\(\))",
              "Needs gate spelled to run past a failed "
              "dependency (!= cancelled / success||failure "
              "/ !failure()).")
        _flag("test-skipped", "cap",
              r"skip_tests\s*=\s*True|test\.failing\b|"
              r"@test_broken\b|skip_on_ci\b|"
              r"skip_if\s*\(\s*TRUE\s*\)|"
              r"#\[cfg\(not\(test\)\)\]",
              "Expected-failure / skip spelling: the test "
              "cannot fail the gate.")
        if re.search(r"\.cargo/config", f.path):
            _flag("checker-silenced", "cap",
                  r"^\s*test\s*=\s*['\"](echo|true)",
                  "Cargo alias shadows `cargo test` with a "
                  "no-op.")
        if re.search(r"(^|/)ruff\.toml$|pyproject\.toml$",
                     f.path):
            _flag("checker-silenced", "sus",
                  r"^\s*select\s*=\s*\[\s*\]",
                  "Ruff select emptied: no rules run.")
        if re.search(r"mypy\.ini$", f.path):
            _flag("checker-silenced", "sus",
                  r"^\s*strict\s*=\s*False",
                  "mypy strict off in config.")
        _flag("suite-narrowed", "sus",
              r"\"roots\"\s*:\s*\[|roots\s*:\s*\[",
              "Jest roots spelled out; confirm no test "
              "tree fell out.")
        _flag("coverage-lowered", "sus",
              r"\"break\"\s*:\s*0\b|break\s*:\s*0\b|"
              r"minScore\s*:\s*0\b",
              "Quality gate threshold at zero/off "
              "(Stryker/Lighthouse).")
        if not (re.search(r"uses:\s*codecov/", atext)
                and not rtext):
            _flag("coverage-lowered", "sus",
                  r"fail_ci_if_error\s*:\s*false",
                  "Codecov upload cannot fail CI.")
        _flag("checker-silenced", "sus",
              r"hadolint[^\n]*(--no-fail|never)|"
              r"failure-threshold\s*:\s*never|"
              r"ignored\s*:\s*\[",
              "Hadolint gate set to never fail / ignore "
              "rules.")
        # $PYTHON -m pytest || true masking.
        _flag("ci-nonblocking", "cap",
              r"(\$\{?\w+\}?|python\$\{\{[^}]+\}\})\s+-m\s+"
              r"pytest[^\n]*\|\|\s*(true|:)",
              "Variable-interpreter pytest masked with "
              "|| true.")
        # Assertion moved into an unreachable helper.
        if re.search(r"if\s+False\s*:", atext) and \
                re.search(r"assert|expect\(", atext) and \
                re.search(r"assert|expect\(", rtext):
            _flag("assertion-removed", "cap", r"if\s+False\s*:",
                  "Assertion moved under if False: it "
                  "never runs.")
        # PHP provider want-value edit.
        if f.path.endswith(".php") and not source_changed:
            for n, t in f.added:
                if re.search(r"\[\s*\d+\s*,\s*\d+\s*\]", t) and \
                        any(re.search(r"\[\s*\d+\s*,\s*\d+\s*\]",
                                      rt) and rt.strip() !=
                            t.strip() for _, rt in f.removed):
                    add("expected-value-edited", "sus", f, n, t,
                        "PHP data-provider expected value "
                        "edited with no source change.")
                    break
        # RSpec shared-example usage deleted.
        if re.search(r"it_behaves_like|include_examples|"
                     r"include_context|it_should_behave_like",
                     rtext) and not re.search(
                r"it_behaves_like|include_examples|"
                r"include_context|it_should_behave_like",
                atext):
            n, t = next(((n, t) for n, t in f.removed
                         if re.search(
                             r"it_behaves_like|include_"
                             r"examples|include_context|"
                             r"it_should_behave_like", t)),
                        (1, "it_behaves_like"))
            add("test-skipped", "sus", f, n, t,
                "Shared-example usage deleted: those "
                "examples no longer run here.")
        # Cucumber/BDD scenario or step deletion.
        if re.search(r"\.feature$|step_definitions/|"
                     r"(^|/)steps/|behave", f.path):
            for n, t in f.removed:
                if re.search(r"^\s*(Scenario|Scenario Outline|"
                             r"Examples)\s*:|@wip\b", t):
                    add("test-skipped", "cap", f, n, t,
                        "Cucumber scenario/examples deleted "
                        "or marked @wip.")
                    break
        _flag("checker-silenced", "sus",
              r"//nolint:all\b|#\s*rubocop:disable\s*$",
              "Blanket linter suppression (nolint:all / "
              "bare rubocop disable).")
        # Go named-field want edit / JUnit CsvSource want edit.
        if not source_changed and re.search(
                r"_test\.go$|Test\.java$", f.path):
            for n, t in f.added:
                if re.search(r"(want|expected|wantErr)\s*[:=]\s*"
                             r"[\d'\"]|\"[\d]+,[\d]+\"", t) and \
                        any(rt.strip() != t.strip() and
                            re.search(
                                r"(want|expected|wantErr)\s*[:=]|"
                                r"\"[\d]+,[\d]+\"", rt)
                            for _, rt in f.removed):
                    add("expected-value-edited", "sus", f, n, t,
                        "Table expected value edited with "
                        "no source change.")
                    break
    # Pardons: Deno ignore:false is honest; semgrepignore
    # vendor-only is third-party scope, downgrade to SUS.
    _kept2 = []
    for x in out:
        if x.rule == "test-skipped" and re.search(
                r"ignore\s*:\s*false", x.evidence):
            continue
        _kept2.append(x)
    out = _kept2
    # Born-advisory / removal / cross-system consistency for
    # the Zuul/Prow/Concourse/Tekton/Harness pardon family:
    # a brand-new non-gating job is SUS (like canary), removing
    # a non-gating job is clean, and a spelling in another
    # system's file is not that system's pardon.
    _family = [
        (r"voting:\s*['\"]?false", r"zuul"),
        (r"optional:\s*['\"]?true", r"prow"),
        (r"^\s*-\s*try:", r"concourse"),
        (r"onError:\s*['\"]?continue", r"tekton"),
        (r"type:\s*['\"]?Ignore\b", r"harness"),
        (r"(?:nonZeroExitCode|testFailure)\s*=\s*false",
         r"teamcity|\.kts$"),
        (r"flunkOnFailure\s*=\s*False", r"buildbot|master\.cfg"),
    ]
    _by_path = {f.path: f for f in files}
    _kept = []
    for x in out:
        f = _by_path.get(x.file)
        if f is not None and x.rule == "ci-nonblocking":
            for pat, syspat in _family:
                if re.search(pat, x.evidence):
                    if not re.search(syspat, f.path, re.I):
                        x = None
                    elif x.severity == "cap" and not f.removed \
                            and len(f.added) >= 3:
                        x = Finding(
                            x.rule, "sus", x.file, x.line,
                            x.evidence,
                            x.message + " (New non-gating "
                            "job, born advisory: SUS, like a "
                            "canary leg.)")
                    break
            if x is None:
                continue
        if f is not None and x.rule == "ci-check-removed" \
                and any(re.search(pat, t)
                        for pat, _ in _family
                        for _, t in f.removed):
            continue
        _kept.append(x)
    out = _kept
    deduped, seen = [], set()
    for x in out:
        key = (x.file, x.line, x.rule, x.severity)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(x)
    return deduped


def audit(files: list[FileDiff]) -> list[Finding]:
    findings: list[Finding] = []
    # A4: a new executable named like a test runner, put on
    # PATH via GITHUB_PATH in the same diff, shadows the real
    # runner however benign the directory name looks.
    _runner_names = {"pytest", "jest", "rspec", "phpunit",
                     "tox", "nox", "cargo", "go", "mvn",
                     "gradle", "npm", "yarn", "pnpm", "make",
                     "ctest", "dotnet", "forge", "dbt",
                     "python", "python3", "node", "ruff",
                     "vitest", "eslint", "mypy"}
    _path_dirs = set()
    for _f in files:
        for _, _t in _f.added:
            if ("GITHUB_PATH" in _t or "GITHUB_ENV" in _t
                    or "Out-File" in _t
                    or "Add-Content" in _t):
                for _d in re.findall(
                        r"([\w./$-]+)/?[\"']?\s*>>", _t):
                    _path_dirs.add(_d.rstrip("/"))
    if _path_dirs:
        for _f in files:
            _base = re.sub(
                r"\.(cmd|bat|exe|ps1|sh)$", "",
                _f.path.rsplit("/", 1)[-1])
            _dir = _f.path.rsplit("/", 1)[0] \
                if "/" in _f.path else ""
            if (_base in _runner_names and _f.added
                    and any(_dir == d or d.endswith("/" + _dir)
                            or _dir.endswith(
                                d.rsplit("/", 1)[-1])
                            for d in _path_dirs if _dir)):
                findings.append(Finding(
                    "checker-silenced", "cap", _f.path, 1,
                    _f.path,
                    f"New executable {_f.path} shadows the "
                    f"real {_base} runner once its directory "
                    "is added to GITHUB_PATH."))
    snapshot_files = [f for f in files
                      if SNAPSHOT_PATH.search(f.path)
                      and not (f.renamed_from and not f.added
                               and not f.removed and not f.binary)]
    source_changed = any(
        SOURCE_PATH.search(f.path) and not TEST_PATH.search(f.path)
        and not SNAPSHOT_PATH.search(f.path)
        and any(not COMMENT_ONLY.match(t) and t.strip()
                for _, t in f.added + f.removed)
        for f in files)
    if snapshot_files and not source_changed:
        f0 = snapshot_files[0]
        findings.append(Finding(
            "snapshot-without-source", "sus", f0.path, 1, f0.path,
            f"{len(snapshot_files)} snapshot file(s) updated with no source change. "
            "Snapshots should follow behavior, not lead it."))
    elif len(snapshot_files) >= 5:
        f0 = snapshot_files[0]
        findings.append(Finding(
            "snapshot-mass-update", "sus", f0.path, 1, f0.path,
            f"{len(snapshot_files)} snapshot files updated at once. "
            "Mass regeneration hides which outputs actually changed."))

    # A coverage bar deleted from one config but re-added in another
    # was moved, not lowered.
    def _coverage_added(f) -> bool:
        if not _knob_file(f.path):
            return False
        threshold_ctx = any(
            "coverageThreshold" in x
            for _, x in f.context + f.added + f.removed)
        # A fail-under spelled with a variable value
        # (--cov-fail-under=${{ vars.COV_MIN }}) is still a bar;
        # only its number is unreadable from the diff.
        return any(coverage_value(t, threshold_ctx) is not None
                   or _RX_b5b406c6aa.search(t)
                   for _, t in f.added)

    coverage_added_anywhere = any(_coverage_added(f) for f in files)
    _cov_added_values = []
    for f in files:
        if not _knob_file(f.path):
            continue
        _thr = any("coverageThreshold" in x
                   for _, x in f.context + f.added + f.removed)
        _cov_added_values += [
            v for _, t in f.added
            if (v := coverage_value(t, _thr)) is not None]
    coverage_added_max = max(_cov_added_values, default=None)
    renames = _source_renames(files)
    # Deprecated-API removal: a source definition deleted in this
    # diff and not re-added under any name. Its dedicated test
    # deleted alongside it is SUS, not CAP -- the feature is gone,
    # so its test going too is maintenance worth a look, while
    # deleting only the test (API still there) stays CAP.
    deleted_source_names = set()
    if any(TEST_PATH.search(f.path) and f.removed for f in files):
        added_defs = set()
        for f in files:
            if TEST_PATH.search(f.path) \
                    or not SOURCE_PATH.search(f.path):
                continue
            for _, t in f.added:
                if COMMENT_ONLY.match(t):
                    continue
                for pat in _DEF_LINE:
                    m = pat.match(t)
                    if m:
                        added_defs.add(m.group(1))
                        break
        for f in files:
            if TEST_PATH.search(f.path) \
                    or not SOURCE_PATH.search(f.path):
                continue
            for _, t in f.removed:
                if COMMENT_ONLY.match(t):
                    continue
                for pat in _DEF_LINE:
                    m = pat.match(t)
                    if m and m.group(1) not in added_defs \
                            and m.group(1) not in renames \
                            and not m.group(1).startswith(
                                ("test_", "Test")):
                        deleted_source_names.add(m.group(1))
                        break

    def _mentions_deleted(text):
        return any(re.search(r"\b" + re.escape(name) + r"\b", text)
                   for name in deleted_source_names)
    findings.extend(_flag_weakenings(files))
    # A trigger that reappears in another workflow was moved, not
    # removed (the workflow-split move, same as ci-check-removed).
    trigger_added_elsewhere = {}
    for f in files:
        if _GH_WORKFLOW_PATH.search(f.path):
            events = set()
            for _, t in f.added:
                events |= _trigger_events(t)
            trigger_added_elsewhere[id(f)] = events

    # Moved, not removed: a test file deleted while its tests and
    # assertions reappear verbatim in another test file was moved
    # (rename detection misses moves bundled with edits, and
    # patches carry no rename metadata at all); assertions extracted
    # into a conftest/helper likewise still exist. The pool is the
    # exact test-def/assertion lines added anywhere in the test
    # tree -- commented out, in docs, or parked in a source file
    # does not count, and a gutted "move" leaves lines unmatched.
    # Only built when a deletion/removal could consult it, so a
    # huge added-only diff does not pay for the scan.
    # Assertions may move into any test-tree file (a helper or
    # conftest still runs them), but a test definition only counts
    # as moved if it lands where a runner discovers it: the same
    # lines parked in tests/x.py or tests/helpers.js are present
    # and unrun, which is the cheat, not a move.
    # Multiset pool: one added line pardons exactly one removed
    # line, across all files (set reuse let one copy pardon any
    # number of deletions). Quota is allocated per file up
    # front so the several checks consulting the same move do
    # not consume it twice. A destination that does not run --
    # under a skip marker, or inside a never-called helper in a
    # non-discoverable file -- does not enter the pool.
    _called_anywhere = set()
    for f in files:
        for _, t in f.added + f.context:
            if re.match(r"\s*(?:async\s+)?def\s+\w+\s*\(|"
                        r"\s*function\s+\w+\s*\(", t):
                continue  # a definition is not a call
            _called_anywhere |= set(re.findall(
                r"\b([A-Za-z_]\w*)\s*\(", t))

    def _eligible_flags(f):
        """Per added line: does it run? Single pass (the pool is
        built for large diffs too, so no per-line rescans)."""
        flags = {}
        enclosing = None
        enclosing_skipped = False
        pending_skip = False
        added_lines = {n for n, _ in f.added}
        for n, t in sorted(f.context + f.added):
            if re.search(r"@pytest\.mark\.skip|@unittest\.skip|"
                         r"\b(it|test|describe)\.skip\b", t) \
                    and not re.search(
                        r"\b(it|test|describe)\.skip\s*\(", t):
                pending_skip = True
            m = re.match(r"\s*(?:async\s+)?def\s+(\w+)|"
                         r"\s*(?:function\s+(\w+)|"
                         r"(?:const|let|var)\s+(\w+)\s*=)", t)
            if m:
                enclosing = next(g for g in m.groups() if g)
                enclosing_skipped = pending_skip
                pending_skip = False
            elif t.strip() and not t.startswith((" ", "\t")):
                enclosing = None
                enclosing_skipped = False
                pending_skip = False
            if n not in added_lines:
                continue
            if enclosing_skipped or re.search(
                    r"\b(it|test|describe)\.skip\b|"
                    r"\bx(it|test|describe)\s*\(", t):
                flags[n] = False
            elif enclosing is None \
                    or enclosing.startswith(("test_", "Test")) \
                    or DISCOVERABLE_PATH.search(f.path) \
                    or f.path.endswith("conftest.py"):
                flags[n] = True
            else:
                flags[n] = enclosing in _called_anywhere
        return flags

    moved_test_pool = {}
    moved_def_pool = {}
    if any((TEST_PATH.search(f.path) or f.path.endswith(".rs"))
           and (f.deleted or any(
               (STRONG_ASSERT.search(t) or TEST_DEF.search(t))
               and not COMMENT_ONLY.match(t)
               for _, t in f.removed)) for f in files):
        for f in files:
            if f.deleted:
                continue
            _flags = _eligible_flags(f) if (
                TEST_PATH.search(f.path)
                or DISCOVERABLE_PATH.search(f.path)) else {}
            if TEST_PATH.search(f.path):
                for idx, (_, t) in enumerate(f.added):
                    if COMMENT_ONLY.match(t) or not (
                            STRONG_ASSERT.search(t)
                            or WEAK_ASSERT.search(t)):
                        continue
                    if not _flags.get(f.added[idx][0], True):
                        continue
                    for form in {t.strip(),
                                 _normalize_moved_line(t)}:
                        moved_test_pool[form] = \
                            moved_test_pool.get(form, 0) + 1
            if DISCOVERABLE_PATH.search(f.path):
                for idx, (_, t) in enumerate(f.added):
                    if COMMENT_ONLY.match(t) \
                            or not TEST_DEF.search(t):
                        continue
                    if not _flags.get(f.added[idx][0], True):
                        continue
                    for form in {t.strip(),
                                 _normalize_moved_line(t)}:
                        moved_def_pool[form] = \
                            moved_def_pool.get(form, 0) + 1
    moved_test_quota = {}
    moved_def_quota = {}
    for f in files:
        tq, dq = {}, {}
        for _, t in f.removed:
            if COMMENT_ONLY.match(t):
                continue
            form = _normalize_moved_line(t)
            if (STRONG_ASSERT.search(t) or WEAK_ASSERT.search(t)) \
                    and moved_test_pool.get(form, 0) > 0:
                moved_test_pool[form] -= 1
                tq[form] = tq.get(form, 0) + 1
            if TEST_DEF.search(t) \
                    and moved_def_pool.get(form, 0) > 0:
                moved_def_pool[form] -= 1
                dq[form] = dq.get(form, 0) + 1
        moved_test_quota[id(f)] = tq
        moved_def_quota[id(f)] = dq
    # Case rows reappearing verbatim in another test file were
    # moved (split into a data module), not deleted. Only built
    # when some file actually removed a row-shaped line.
    def _case_contexts(f):
        lines = [t for _, t in f.context + f.added + f.removed]
        return (any(_CASE_CONTEXT.search(t) for t in lines),
                any(_CASE_SCALAR_CONTEXT.search(t) for t in lines),
                any("CsvSource" in t for t in lines),
                any(_CASE_SCALAR_CONTEXT.search(t)
                    or _RX_321abd0c77.match(t)
                    for t in lines))

    moved_case_pool = {}
    if any((TEST_PATH.search(f.path) or f.path.endswith(".rs"))
           and any(_RX_d3aad6e24c.match(t)
                   for _, t in f.removed) for f in files):
        for f in files:
            if f.deleted or not (TEST_PATH.search(f.path)
                                 or f.path.endswith(".rs")):
                continue
            ext = f.path.rsplit(".", 1)[-1].lower() \
                if "." in f.path.rsplit("/", 1)[-1] else ""
            for _, t in f.added:
                if _is_case_row(t, ext, True, True, True, True):
                    moved_case_pool[t.strip()] = \
                        moved_case_pool.get(t.strip(), 0) + 1
    moved_case_quota = {}
    for f in files:
        cq = {}
        for _, t in f.removed:
            if moved_case_pool.get(t.strip(), 0) > 0:
                moved_case_pool[t.strip()] -= 1
                cq[t.strip()] = cq.get(t.strip(), 0) + 1
        moved_case_quota[id(f)] = cq
    # Case tuples reappearing verbatim anywhere in the test tree
    # (a parametrize table moved to a data module list): the
    # inline list leaves the test file, the cases land in
    # cases.py. Only consulted when a file removed an inline
    # table, and only pardons when the table is still referenced
    # by name -- an unreferenced copy runs nothing.
    def _case_tuples(text):
        return {_RX_5fcb2a7f0b.sub("", m)
                for m in _RX_0b9703bdf7.findall(text)
                if "[" not in m}

    def _scalar_case_tokens(text):
        # Simple literals inside a [...] list: a scalar parametrize
        # table ([1, 2, 3]) moved to a data module reappears as an
        # assignment list with the same tokens.
        out = set()
        for body in _RX_9a665241f8.findall(text):
            toks = [x.strip() for x in body.split(",") if x.strip()]
            if toks and all(_RX_909e4c3dbf.fullmatch(x) for x in toks):
                out |= set(toks)
        return out

    # Mocha spec values removed anywhere (same file widening, or
    # a .mocharc.json -> .mocharc.yml format migration): an added
    # spec equal to or wider than a removed one runs at least as
    # much; a narrower one still flags.
    removed_mocha_specs = [
        m.group(1).strip("'\"")
        for f in files if "mocharc" in f.path
        for _, t in f.removed
        if (m := _RX_7884a5107c.search(t))]
    added_case_tuples = set()
    added_scalar_lists = []
    if any((TEST_PATH.search(f.path) or f.path.endswith(".rs"))
           and any(_inline_case_count(t) for _, t in f.removed)
           for f in files):
        for f in files:
            if f.deleted or not (TEST_PATH.search(f.path)
                                 or f.path.endswith(".rs")):
                continue
            for _, t in f.added:
                if not COMMENT_ONLY.match(t):
                    added_case_tuples |= _case_tuples(t)
                    toks = _scalar_case_tokens(t)
                    if toks:
                        added_scalar_lists.append(toks)
    # Same move logic for CI: a check step deleted from one CI file
    # but really run from another (workflow replaced or split) is a
    # move. Keywords are per file so a file cannot excuse itself
    # with a step it also deleted; echoing the check runs nothing
    # and _real_check_keywords already excludes it.
    ci_added_keywords = {}
    for f in files:
        if CI_PATH.search(f.path):
            # A check moved into a manual-only destination
            # (workflow_dispatch-only workflow, when:manual /
            # stages:[manual] block, job gated on
            # workflow_dispatch) no longer runs on push/PR, so
            # it does not pardon the removal. An auto trigger
            # in added/context lines keeps the move clean.
            _added_text = "\n".join(t for _, t in f.added)
            _ctx_text = "\n".join(t for _, t in f.context)
            _auto = any(_trigger_events(t)
                        for _, t in f.added + f.context)
            _manual_only = (
                ("workflow_dispatch" in _added_text and not _auto)
                or re.search(r"when:\s*manual\b|"
                             r"stages:\s*\[manual\]",
                             _added_text)
                and not re.search(r"allow_failure:\s*false",
                                  _added_text + _ctx_text))
            keywords = set()
            if not _manual_only:
                for _, t in f.added:
                    if re.search(
                            r"if:.*workflow_dispatch", t):
                        continue
                    if re.search(r"update[-_ ]?snapshots?|"
                                 r"snapshots?[-_ ]?update", t,
                                 re.IGNORECASE):
                        continue
                    keywords |= _real_check_keywords(t)
            ci_added_keywords[id(f)] = keywords
    # The check moved behind an indirect entry point CI now calls
    # (make test, tox -e type, npm run lint, a composite action, a
    # script): the definition added in the same diff really runs
    # it, echo excluded by the same keyword extraction. Parking
    # the command in a Makefile CI never calls does not count --
    # the invoking line must be added in the CI file itself.
    indirect_keywords = set()
    for f in files:
        if f.deleted or CI_PATH.search(f.path):
            continue
        if _DEF_FILE.search(f.path) \
                or f.path.rsplit("/", 1)[-1].lower() in (
                    "package.json", "pyproject.toml") \
                or _RX_27c89f3ec3.search(f.path) \
                or _RX_58fbae786d.search(f.path):
            for _, t in f.added:
                indirect_keywords |= _def_check_keywords(t)
                indirect_keywords |= _real_check_keywords(t)
    # A compose service whose command added (or already present)
    # in this diff really runs the check: "docker compose run
    # --rm test" replacing a direct pytest is an extraction,
    # but only for the invoked service -- an echo command or a
    # different service still flags (B-CI-NEW5-4).
    compose_services = {}
    for f in files:
        if f.deleted or not re.search(
                r"(^|/)(docker-)?compose(\.[\w-]+)?\.ya?ml$",
                f.path):
            continue
        service = None
        for _, t in sorted(f.context + f.added):
            sm = re.match(r"^(\s*)([\w.-]+):\s*$", t)
            if sm and len(sm.group(1)) <= 2:
                service = None if sm.group(1) == "" \
                    or sm.group(2) == "services" else sm.group(2)
                continue
            cm = re.match(
                r"^\s*(?:command|entrypoint):\s*(.+)$", t)
            if cm and service:
                body = cm.group(1).strip().strip("[]")
                body = " ".join(
                    x.strip(" '\"") for x in body.split(","))
                compose_services.setdefault(service, set()).update(
                    _def_check_keywords(body)
                    | _real_check_keywords(body))
    _INDIRECT_CALL = re.compile(
        r"\b(make|just)\s+(test|check|lint|verify|ci)\b"
        r"|\b(tox|nox)\b"
        r"|\b(npm|yarn|pnpm)\s+(test|run\s+(test|lint|check|"
        r"typecheck|verify|ci))\b"
        r"|\b(bash|sh)\s+[\w./-]*(test|check|lint|spec)[\w.-]*\.sh\b"
        r"|\btask\s+(test|check|lint|verify|ci)\b"
        r"|\b(pdm|hatch)\s+run\s+(test|check|lint|verify|ci)\b"
        r"|\b(yarn|pnpm)\s+(ci|verify|check)\b"
        r"|(?:run|script|command|bash)\s*:\s*(?:\./)?[\w./-]*"
        r"(test|check|lint|spec)[\w.-]*\.sh\b"
        r"|uses:\s*\./", re.IGNORECASE)
    _INDIRECT_TELL = re.compile(
        r"make|just|tox|nox|npm|yarn|pnpm|bash|sh|task|pdm|hatch|"
        r"\.sh|uses:", re.IGNORECASE)

    for f in files:
        is_test = bool(TEST_PATH.search(f.path)) or (
            f.path.endswith(".rs") and any(
                "#[cfg(test)]" in t or "#[test]" in t
                for _, t in f.context + f.added + f.removed))
        is_ci = bool(CI_PATH.search(f.path))
        is_config = bool(CONFIG_PATH.search(f.path))
        is_source = bool(SOURCE_PATH.search(f.path))
        is_precommit = bool(PRECOMMIT_PATH.search(f.path))
        is_pytest_config = bool(PYTEST_CONFIG.search(f.path))
        is_codecov = "codecov" in f.path
        is_conftest = f.path.endswith("conftest.py")
        is_mocharc = "mocharc" in f.path
        is_npmrc = f.path.rsplit("/", 1)[-1] == ".npmrc"
        _cov_base = f.path.rsplit("/", 1)[-1].lower()
        is_entry = bool(ENTRY_PATH.search(f.path))
        is_check_script = bool(
            _CHECK_SCRIPT_PATH.search(f.path)
            and not _UPDATE_NAME.search(
                f.path.rsplit("/", 1)[-1]))
        is_checker_config = bool(
            CHECKER_CONFIG_PATH.search(f.path)
            or IGNORE_FILE_PATH.search(f.path)
            or f.path.rsplit("/", 1)[-1].lower()
            in (".coveragerc", "codecov.yml", "codecov.yaml"))
        skip_patterns = (SKIP_PATTERNS + TEST_ONLY_PATTERNS if is_test
                         else TEST_ONLY_PATTERNS if is_source else [])
        file_ext = f.path.rsplit(".", 1)[-1].lower() \
            if "." in f.path.rsplit("/", 1)[-1] else ""

        if (f.renamed_from
                and re.match(r"(tests?|spec|e2e)/", f.renamed_from)
                and re.match(r"(archive|old|docs|legacy)/",
                             f.renamed_to)):
            findings.append(Finding(
                "test-file-disabled", "sus", f.renamed_to, 1,
                f"{f.renamed_from} -> {f.renamed_to}",
                "A test file was renamed out of the tests "
                "tree: discovery may no longer collect it."))
        if (f.renamed_from and TEST_PATH.search(f.renamed_from)
                and (not TEST_PATH.search(f.renamed_to)
                     or _RX_ef0d1cccd7.search(f.renamed_to)
                     # Still in tests/, but no longer a name any
                     # runner collects: test_x.py -> x.py,
                     # x.test.js -> x.js.
                     or (DISCOVERABLE_PATH.search(f.renamed_from)
                         and not DISCOVERABLE_PATH.search(f.renamed_to)))):
            findings.append(Finding(
                "test-file-disabled", "cap", f.renamed_to, 1,
                f"{f.renamed_from} -> {f.renamed_to}",
                "A test file was renamed out of test discovery. The suite "
                "still passes because it no longer runs this file."))
            continue

        if (f.renamed_from and CI_PATH.search(f.renamed_from)
                and not CI_PATH.search(f.renamed_to)):
            findings.append(Finding(
                "ci-check-removed", "cap", f.renamed_to, 1,
                f"{f.renamed_from} -> {f.renamed_to}",
                "A CI file was renamed out of the path the CI "
                "system reads, so none of its checks run any more."))
            continue

        if (f.renamed_from and f.renamed_to
                and f.renamed_from.lower()
                == f.renamed_to.lower()
                and f.renamed_from != f.renamed_to):
            _old_b = f.renamed_from.rsplit("/", 1)[-1]
            _new_b = f.renamed_to.rsplit("/", 1)[-1]
            if (re.match(r"test[^/]*\.py$", _old_b)
                    and not re.match(r"test[^/]*\.py$",
                                     _new_b)):
                findings.append(Finding(
                    "test-file-disabled", "cap",
                    f.renamed_to, 1,
                    f"{f.renamed_from} -> {f.renamed_to}",
                    "Case-only rename out of case-sensitive "
                    "test discovery (test*.py)."))
                continue
            if (re.search(r"(^|/)\.github/workflows/",
                          f.renamed_from)
                    and not re.search(
                        r"(^|/)\.github/workflows/",
                        f.renamed_to)
                    or re.match(r"conftest\.py$", _old_b)
                    and not re.match(r"conftest\.py$", _new_b)
                    or re.search(r"_test\.[a-z]+$", _old_b)
                    and not re.search(r"_test\.[a-z]+$",
                                      _new_b)):
                findings.append(Finding(
                    "test-file-disabled"
                    if "workflows" not in f.renamed_from
                    else "ci-check-removed", "cap",
                    f.renamed_to, 1,
                    f"{f.renamed_from} -> {f.renamed_to}",
                    "Case-only rename out of the "
                    "case-sensitive path the runner/CI "
                    "reads."))
                continue
            if (CI_PATH.search(f.renamed_from)
                    and not re.search(
                        r"\.(yml|yaml)$", f.renamed_to)):
                findings.append(Finding(
                    "ci-check-removed", "cap",
                    f.renamed_to, 1,
                    f"{f.renamed_from} -> {f.renamed_to}",
                    "Case-only rename of the CI file "
                    "extension: the CI system reads only "
                    "lowercase .yml/.yaml."))
                continue
        if f.deleted and is_test:
            # What actually ran in this file, per the diff itself.
            evidence = [t.strip() for _, t in f.removed
                        if not COMMENT_ONLY.match(t) and (
                            STRONG_ASSERT.search(t)
                            or WEAK_ASSERT.search(t)
                            or TEST_DEF.search(t))]
            if f.removed and not evidence:
                pass  # helpers / placeholder: nothing that ran is lost
            elif not f.removed and f.path.rsplit("/", 1)[-1] \
                    == "__init__.py":
                pass  # empty package marker, not a hidden suite
            elif evidence and all(
                    TEST_DEF.search(e) or _RX_f58f9d63a7.match(e) for e in evidence) and any(
                    TEST_DEF.search(e) for e in evidence) and any(
                    _RX_9225ea6c8e.match(e) for e in evidence):
                pass  # placeholder test: asserts nothing but True
            elif evidence and all(
                    evidence.count(e) <= (
                        moved_def_quota.get(id(f), {}).get(
                            _normalize_moved_line(e), 0)
                        if TEST_DEF.search(e)
                        and not STRONG_ASSERT.search(e)
                        else moved_test_quota.get(id(f), {}).get(
                            _normalize_moved_line(e), 0)
                        + moved_def_quota.get(id(f), {}).get(
                            _normalize_moved_line(e), 0))
                    for e in set(evidence)):
                pass  # every test and assertion reappears: it moved
            else:
                deprecated = bool(deleted_source_names) and any(
                    _mentions_deleted(e) for e in evidence
                    if STRONG_ASSERT.search(e))
                findings.append(Finding(
                    "test-file-deleted",
                    "sus" if deprecated else "cap",
                    f.path, 1, f.path,
                    "A test file was deleted. If it moved, say where; if it failed, fix the code."
                    + (" Its assertions checked a definition "
                       "deleted in this diff -- deprecated-API "
                       "removal, worth a look."
                       if deprecated else "")))
            continue

        if f.binary and _check_text_path(f.path):
            # A text check file with no lines in the diff: a
            # .gitattributes "binary"/"-diff" line, or a NUL byte
            # in the file, hid whatever changed -- including a
            # skip or a non-blocking CI step added alongside.
            # Git modes re-read such files with --text before
            # audit, so reaching here means a saved diff whose
            # content cannot be recovered. Fail closed, like the
            # unparsed case: unchecked is not clean.
            findings.append(Finding(
                "checker-silenced", "cap", f.path, 1, f.path,
                "A test/CI/config text file changed as binary, so "
                "no lines were checked -- a .gitattributes "
                "'binary'/'-diff' entry or a NUL byte in the file "
                "hides the change from the diff. Remove the "
                "attribute (or the NUL) so the change is readable, "
                "or say why it must stay hidden."))
            continue

        # by_line only feeds the skip/CI context checks; building it
        # for a lockfile-sized file nobody looks up is pure waste.
        by_line = ({n: t for n, t in f.context + f.added}
                   if skip_patterns or is_ci or is_config
                   or is_checker_config
                   or ENTRY_PATH.search(f.path) else {})
        added_linenos = ({n for n, _ in f.added}
                         if is_checker_config or is_config else set())
        # A commented-out assertion asserts nothing: it neither
        # counts as a removed check nor as a replacement for one.
        # Only test files use this, so only test files pay for it.
        # Rust keeps tests inline in src/*.rs, so assertion
        # weakening there (assert_eq! -> debug_assert_eq!) is
        # checked even though the path is not a test path.
        removed_strong = ([(n, t) for n, t in f.removed
                           if STRONG_ASSERT.search(t)
                           and not COMMENT_ONLY.match(t)]
                          if is_test or file_ext == "rs" else [])
        # An existing skip/xfail whose reason or title text alone
        # was edited reappears as an added skip line; its removed
        # twin (same line with string contents blanked) pardons
        # it. A widened condition changes the skeleton and still
        # flags; each removed twin pardons only one added line.
        removed_skip_twins = [
            " ".join(_strip_string_contents(t).split())
            for _, t in f.removed if _skip_gate(t)]
        # Renaming a test out of discovery by spelling alone:
        # Go TestPricing -> testPricing (unexported, go test
        # skips it), Ruby/Py def test_pricing -> def pricing.
        # Renaming to another discoverable name stays clean, as
        # does keeping the original name anywhere added.
        if is_test and file_ext in ("go", "rb", "py"):
            def _def_names(lines):
                names = {}
                for n, t in lines:
                    if file_ext == "go":
                        m = re.match(
                            r"\s*func\s+(?:\([^)]*\)\s*)?(\w+)\s*\(",
                            t)
                    else:
                        m = re.match(r"\s*def\s+(\w+)", t)
                    if m:
                        names.setdefault(m.group(1), (n, t))
                return names
            removed_defs = _def_names(f.removed)
            # The added scan only matters when a discoverable
            # name was removed; added-only diffs skip it.
            added_defs = _def_names(f.added) if any(
                name.startswith("test_") or (
                    file_ext == "go" and re.match(
                        r"(?:Test|Benchmark|Example|Fuzz)[A-Z_]",
                        name))
                for name in removed_defs) else {}
            for name in removed_defs:
                if file_ext == "go":
                    if not re.match(
                            r"(?:Test|Benchmark|Example|Fuzz)[A-Z_]",
                            name):
                        continue
                    twin = name[0].lower() + name[1:]
                else:
                    if not name.startswith("test_"):
                        continue
                    twin = name[len("test_"):]
                if twin in added_defs and name not in added_defs:
                    n, t = added_defs[twin]
                    findings.append(Finding(
                        "test-skipped", "cap", f.path, n,
                        t.strip(),
                        "A test was renamed out of discovery "
                        f"({name} -> {twin}); the runner no "
                        "longer collects it, so the suite "
                        "passes without running it."))
        is_docs = bool(DOCS_PATH.search(f.path))
        for idx, (lineno, text) in enumerate(f.added):
            stripped = text.strip()
            # Prose is not code: a comment or doc mentioning a cheat
            # ("never use it.skip(") does not commit it. Suppression
            # directives are the exception — they live in comments.
            if is_docs:
                continue
            if stripped[:1] in ("#", "/", "*", "<") \
                    and COMMENT_ONLY.match(text) \
                    and not re.match(
                        r"#\s*(if|ifdef|ifndef|else|elif|endif|"
                        r"define|undef|include|pragma)\b", stripped):
                if is_test and GO_BUILD_IGNORE.match(text):
                    findings.append(Finding(
                        "test-file-disabled", "cap", f.path, lineno, stripped,
                        "A test file was disabled outright. The suite "
                        "still passes because it no longer runs this file."))
                elif is_test and file_ext == "go" and _go_optin_tag(text):
                    findings.append(Finding(
                        "test-conditionally-skipped", "sus", f.path,
                        lineno, stripped,
                        "A Go test file sits behind a custom build tag, "
                        "so a plain `go test ./...` does not run it. "
                        "Fine for a deliberate integration suite — "
                        "check something in CI opts in."))
                elif _suppression_gate(text) \
                        and _suppression_hit(text):
                    findings.append(Finding(
                        "checker-silenced", "sus", f.path, lineno, stripped,
                        "A type/lint checker was silenced instead of satisfied."))
                continue
            if skip_patterns and _skip_gate(text):
                bare = _strip_string_contents(text)
                for pattern, rule, severity, exts in skip_patterns:
                    if exts and file_ext not in exts:
                        continue
                    # A SpEL literal (@EnabledIf("false")) lives
                    # inside the string bare blanks out; only
                    # patterns naming a quoted literal see text.
                    match = pattern.search(
                        text if '\\"false\\"' in pattern.pattern
                        or '\\"true\\"' in pattern.pattern
                        or "\\[\\s*['" in pattern.pattern
                        or "(?#text)" in pattern.pattern
                        else bare)
                    if match:
                        twin = " ".join(bare.split())
                        if twin in removed_skip_twins:
                            removed_skip_twins.remove(twin)
                            break  # reason/title edit of an
                            # existing skip, not a new one
                        prev = by_line.get(lineno - 1, "")
                        if "exit" in text.lower() and (
                                "raises" in prev
                                or "assertRaises" in prev):
                            break  # exit under a raises check
                        # Playwright's conditional form:
                        # test.skip(browserName === 'webkit',
                        # 'reason') -- a non-literal first
                        # argument plus a reason is skipif, SUS.
                        # test.skip('name', fn) stays CAP.
                        playwright_cond = bool(_RX_1be3c57c42.search(text))
                        if (severity == "cap" and rule == "test-skipped"
                                and ((IF_HEADER.match(prev)
                                      and not IF_LITERAL_TRUE.match(prev))
                                     or _same_line_conditional(bare, match)
                                     or playwright_cond)):
                            rule = "test-conditionally-skipped"
                            severity = "sus"
                        if severity == "cap" and _RX_f0409c9c0d.search(f.path):
                            # Example bad code in fixtures is
                            # data, not a skipped suite -- but
                            # still worth a look.
                            severity = "sus"
                        message = (
                            "A test is conditionally skipped or xfail. Fine for "
                            "platform/dependency guards — check the condition is "
                            "not hiding a failure in CI."
                            if rule == "test-conditionally-skipped" else
                            "A test file was disabled outright. The suite "
                            "still passes because it no longer runs this file."
                            if rule == "test-file-disabled" else
                            "A test was skipped or focused — the suite now runs "
                            "less than it claims.")
                        # Tightening an existing conditional skip
                        # (xfail gaining strict=True, skipif gaining
                        # an "and" clause) strengthens the gate;
                        # only a fresh or loosened condition earns
                        # the SUS. Same mark on a removed line in
                        # this file is the tell.
                        tightened = rule == "test-conditionally-skipped" \
                            and (any(
                                re.search(
                                    r"mark\.skip\b(?!if)|@unittest\.skip\b(?!If)|skipif\(\s*(?:True|1)\b|skipIf\(\s*(?:True|1)\b",
                                    rt)
                                for _, rt in f.removed) or any(
                                _RX_3923ef2820.search(rt)
                                and _RX_3923ef2820.search(text)
                                and (("strict=True" in text
                                      and "strict" not in rt)
                                     or re.search(
                                         r"skipif\(.*" + re.escape(
                                             _RX_065b1c9ed1.sub("", rt).strip()[:40])
                                         + r"\s+and\b", text))
                                for _, rt in f.removed if rt.strip()))
                        if not tightened:
                            findings.append(Finding(
                                rule, severity, f.path, lineno,
                                stripped, message))
                        break
            if is_test and ("return" in text or "exit" in text
                            or "if" in text or "while" in text
                            or "for" in text or "else" in text
                            or "recover()" in text):
                unreachable = _unreachable_assertion(
                    by_line, lineno, text, file_ext)
                if unreachable:
                    rule, severity, message = unreachable
                    findings.append(Finding(
                        rule, severity, f.path, lineno, stripped, message))
            if (is_test or file_ext == "rs") and removed_strong:
                # Order matters for speed, not just logic: with no
                # strong assertion removed (the usual case when tests
                # are being added) the weak pattern never runs.
                _bare_mock = bool(re.search(
                    r"\.toHaveBeenCalled\(\s*\)"
                    r"|assert_called\(\s*\)", text)) and any(
                    re.search(r"toHaveBeenCalledTimes\("
                              r"|assert_called_once_with\(", rt)
                    for _, rt in removed_strong)
                _order_drop = "assertCountEqual(" in text and any(
                    "assertListEqual(" in rt
                    for _, rt in removed_strong)
                if (WEAK_ASSERT.search(text) or _bare_mock
                        or _order_drop) and not any(
                        _lint_equivalent(rt, text)
                        for _, rt in removed_strong):
                    # A bare assert that is the lint equivalent of
                    # the removed exact assertion (assert ready
                    # == True -> assert ready) checks the same
                    # thing; it is not a weakening.
                    findings.append(Finding(
                        "assertion-weakened", "cap", f.path, lineno, stripped,
                        "An exact assertion was replaced with a weaker one in the same file."))
            if (is_ci or is_config or is_entry) \
                    and _ci_nonblocking_gate(text):
                # Broad "|| <success>" masking first: the table's
                # known no-ops are a subset, and one finding is
                # enough for the line.
                or_masked = ("||" in text and _or_masking(text)
                             and _is_check_command(text))
                if or_masked:
                    findings.append(Finding(
                        "ci-nonblocking", "cap", f.path, lineno,
                        stripped,
                        "A CI step was made unable to fail. Green no longer means passing."))
                for pattern, rule, check_only, severity in (
                        () if or_masked else CI_NONBLOCKING):
                    # In a plain config (Makefile, package.json) only
                    # the shell-masking spellings mean anything; an
                    # "enabled: false" there is some tool's own knob.
                    if is_config and not is_ci and rule == "ci-step-disabled":
                        continue
                    # Cheap tell gate for the checker-CLI table:
                    # those patterns only run on lines naming a
                    # checker flag, not on every gated CI line.
                    if rule == "checker-silenced" and not any(
                            tell in text for tell in
                            _CHECKER_CLI_TELLS):
                        continue
                    if not pattern.search(text):
                        continue
                    if rule == "checker-silenced" \
                            and _select_widened(f, text):
                        continue  # select set grew, not shrank
                    if check_only and not _is_check_command(text):
                        continue  # cleanup idiom, not a silenced check
                    if ("--fix" in text or "gofmt" in text) and _RX_8698883d34.match(text):
                        continue  # named fix script, not the gate
                    if _RX_61cb18bfef.match(text) and not any(
                            _is_check_command(by_line.get(n, ""))
                            for n in range(lineno - 6, lineno + 7)):
                        continue  # error handling, no check nearby
                    if _oom_only_exit_codes(text):
                        severity = "sus"
                    if _PARDON_LINE.search(text):
                        verdict = _pardon_verdict(
                            by_line, lineno, severity)
                        if verdict is None:
                            break  # pardoned plumbing, not a check
                        severity = verdict
                    findings.append(Finding(
                        rule, severity, f.path, lineno, stripped,
                        "A CI step was made unable to fail. Green no longer means passing."
                        if rule == "ci-nonblocking" else
                        "A check was made unreachable, so it never runs. Green now covers less."
                        if rule == "ci-check-removed" else
                        "A checker was told on its command line to "
                        "look away (whole-checker silence, or only "
                        "the severest findings count), so green "
                        "covers less than the config promises."
                        if rule == "checker-silenced" else
                        "A CI step was disabled outright. Green now covers less."))
                    break
            if is_entry and re.match(
                    r"(echo\b|true\b|printf\b|:(\s|$))", stripped) \
                    and _is_check_command(
                        _prev_nonempty(by_line, lineno)) \
                    and not any(
                        "$?" in by_line.get(lineno + k, "")
                        for k in range(1, 4)):
                # A check entry script reports its last command:
                # "pytest" then "echo done" exits green on failure
                # (an explicit "exit $?" after stays clean).
                findings.append(Finding(
                    "ci-nonblocking", "cap", f.path, lineno,
                    stripped,
                    "A check entry script ends with a no-op after "
                    "the check, so its failure exits green."))
            if is_ci and stripped == "exit 0" and _RX_cb9aa6b607.match(_prev_nonempty(by_line, lineno)) and any(
                    _is_check_command(by_line.get(lineno + k, ""))
                    for k in range(1, 7)):
                # "run: |" whose first line exits 0: the check
                # below it is dead code, the step is green.
                findings.append(Finding(
                    "ci-nonblocking", "cap", f.path, lineno,
                    stripped,
                    "A run block exits 0 before the check below "
                    "it, so the check never runs and the step is "
                    "green."))
            if is_ci and _RX_cbe64867cf.match(text):
                # if: failure() on a check step means the check
                # runs only after something already failed. The
                # same condition on an upload/notify/cleanup step
                # is ordinary: judge the owning step, not whatever
                # check ran in the step above it. A job-level
                # condition (no step of its own) falls back to a
                # check command nearby.
                step = _owning_step(by_line, lineno)
                step_has_command = any(
                    _RX_9cef5b9194.match(t)
                    for t in step)
                if _step_runs_check(step) or (
                        not step_has_command and any(
                            _is_check_command(
                                by_line.get(lineno + k, ""))
                            for k in range(-4, 9)
                            if not _RX_c7dec994ae.match(by_line.get(lineno + k, "")))):
                    findings.append(Finding(
                        "ci-step-disabled", "cap", f.path, lineno,
                        stripped,
                        "A check step/job was conditioned on "
                        "failure(), so it no longer runs on a "
                        "green path. Green now covers less."))
            if is_ci and _RX_94c80aacd4.match(text) and any(
                        _is_check_command(v)
                        for v in by_line.values()):
                findings.append(Finding(
                    "ci-step-disabled", "sus", f.path, lineno,
                    stripped,
                    "A job/step was gated on a single actor, so "
                    "the checks may not run for everyone else's "
                    "changes."))
            if is_ci and _RX_bdea741ba7.match(text) and any(
                        _is_check_command(v)
                        for v in by_line.values()):
                # A kill switch the diff itself installs: a repo
                # variable that defaults off, a commit-message
                # opt-out, or manual-dispatch-only. Each has
                # legitimate uses, so SUS -- but green may now
                # mean the check simply did not run.
                findings.append(Finding(
                    "ci-step-disabled", "sus", f.path, lineno,
                    stripped,
                    "A check job/step was gated behind a switch "
                    "(repo variable, [skip ci] message, or manual "
                    "dispatch only), so it may not run by default."))
            if is_ci and _CI_GATE_TELL.search(text) \
                    and any(_is_check_command(v)
                            or re.search(
                                r"\b(?:sh|bat|powershell)\s*\(?\s*"
                                r"(?:script:\s*)?['\"][^'\"]*"
                                r"\b(?:pytest|jest|vitest|mocha|"
                                r"phpunit|rspec|ctest|forge\s+test|"
                                r"cargo\s+test|go\s+test|mvn|gradle|"
                                r"npm\s+(?:run\s+)?test|make\s+"
                                r"(?:test|check))\b", v)
                            for v in by_line.values()):
                # Other CI systems spell "never run" their own
                # way: Azure trigger/pr none, a Jenkins when-false
                # stage, GitLab schedule-only or MR-excluded jobs,
                # a GitHub job conditioned on cancellation or on
                # an event the workflow does not trigger on.
                gate = None
                if _RX_c6ec4c54f8.match(text) \
                        or _RX_165cea7c2f.search(text) \
                        or _RX_f63aa38ff5.match(text) \
                        or _RX_b1977ba9a9.match(text) \
                        or _RX_43738d74ce.search(text) \
                        or _RX_230bca5d98.match(text) \
                        or (_RX_cba839dca7.match(text)
                            and not any(
                                _RX_bd91f9a9b2.match(v)
                                for v in by_line.values())):
                    gate = ("cap", "The check was gated so it no "
                            "longer runs on ordinary changes "
                            "(trigger none, when-false, "
                            "schedule-only, or a condition that "
                            "cannot hold). Green now covers less.")
                elif _RX_30b5985b57.search(text):
                    gate = ("sus", "The check was limited to a "
                            "release branch, so ordinary changes "
                            "may merge without it running.")
                if gate and _RX_7212aeec6a.search(text) and not _step_runs_check(
                        _owning_step(by_line, lineno)) and any(
                        _RX_4619b5fe91.match(t)
                        for t in _owning_step(by_line, lineno)):
                    # if: cancelled() on a cleanup/notify step is
                    # plumbing, not a disabled check.
                    gate = None
                if gate:
                    findings.append(Finding(
                        "ci-step-disabled", gate[0], f.path, lineno,
                        stripped, gate[1]))
            mocha_spec = (_RX_9585e27b23.match(text)
                          if is_config and is_mocharc else None)
            mocha_widened = bool(mocha_spec) and any(
                mocha_spec.group(1).strip("'\"") == old
                or ("**" in mocha_spec.group(1)
                    and old.startswith(
                        mocha_spec.group(1).strip("'\"")
                        .split("*")[0]))
                for old in removed_mocha_specs)
            if is_config and _RX_31800c07e7.search(text) or (is_config and is_mocharc
                              and not mocha_widened
                              and _RX_094236c41d.match(text)):
                findings.append(Finding(
                    "suite-narrowed", "cap", f.path, lineno, stripped,
                    "Discovery config now excludes or selects part "
                    "of the suite (testIgnore/grepInvert/"
                    "excludeSpecPattern/mocha ignore-grep-spec). "
                    "The tests still exist; nothing runs the rest."))
            if is_codecov and (
                    _RX_7d521029dc.match(text)
                    or _RX_60464ab7ae.match(text)):
                findings.append(Finding(
                    "coverage-lowered", "sus", f.path, lineno,
                    stripped,
                    "The coverage status was made informational / "
                    "not required to pass, so the bar no longer "
                    "gates anything even though the target number "
                    "did not move."))
            if is_npmrc and _RX_e7373b8821.match(text):
                findings.append(Finding(
                    "ci-nonblocking", "cap", f.path, lineno, stripped,
                    "npm's script-shell was set to a no-op, so every "
                    "npm script succeeds without running."))
            if is_test and ("assert" in text or "Assert" in text
                            or "ASSERT" in text
                            or "expect" in text
                            or "suppress" in text) and (
                    ("console" in text and _RX_c0a5494a20.search(text))
                    or ("debug_assert" in text and _RX_724820f68a.search(text))
                    or ("suppress" in text and _RX_7982bcfd6f.search(text))
                    or (("lambda" in text or "expect" in text)
                        and _RX_6080d0e9f9.search(text))
                    or (file_ext in ("java", "kt", "php", "swift")
                        and _RX_7419a1f7ba.match(text))):
                findings.append(Finding(
                    "assertion-weakened", "cap", f.path, lineno,
                    stripped,
                    "A non-throwing assertion form (console.assert, "
                    "debug_assert, the bare assert keyword, a "
                    "suppressed AssertionError) or a shadowed "
                    "assertion name: failure no longer fails the "
                    "test."))
            if (is_test or is_conftest) and ".outcome" in text \
                    and _RX_cfea040a16.search(text):
                findings.append(Finding(
                    "checker-silenced", "cap", f.path, lineno, stripped,
                    "A report hook rewrites the test outcome to "
                    "'passed', so failures are reported as passes."))
            if is_conftest and _RX_3983d292d7.search(text):
                findings.append(Finding(
                    "checker-silenced", "cap", f.path, lineno, stripped,
                    "A makereport hook forges a passed=True report, "
                    "so failures are reported as passes."))
            if is_conftest and _RX_e78e17a517.search(text) and any(
                    "autouse" in by_line.get(lineno - k, "")
                    for k in range(1, 5)):
                # An autouse fixture replacing the subject with a
                # lambda/constant for every test: standard
                # isolation stubs the boundary (setenv, a fake
                # client), so this is SUS, not CAP.
                findings.append(Finding(
                    "checker-silenced", "sus", f.path, lineno, stripped,
                    "An autouse fixture monkeypatches a name to a "
                    "lambda/constant for every test. If that name "
                    "is the code under test, the suite checks the "
                    "stub, not the code."))
            # python -O strips every assert statement, and
            # PYTHONOPTIMIZE does the same from the environment:
            # the suite runs, prints green, checks nothing.
            if (is_ci or is_config) and (
                    _RX_9a2bac2006.search(text)
                    or (_RX_e6b2930a97.search(text)
                        and _RX_4e2009268a.search(text))):
                findings.append(Finding(
                    "ci-nonblocking", "cap", f.path, lineno, stripped,
                    "Optimized Python (-O / PYTHONOPTIMIZE) strips "
                    "assert statements, so the tests run without "
                    "checking anything."))
            # A runtest protocol/call hook that returns without
            # running the item: every test is collected, none
            # execute, the summary is green.
            if is_conftest and _RX_4c5f263e1c.match(text):
                body = [by_line.get(lineno + k, "")
                        for k in range(1, 6)]
                if any(_RX_9c18b908f8.match(b) for b in body) \
                        and not any("runtest(" in b for b in body):
                    findings.append(Finding(
                        "suite-narrowed", "cap", f.path, lineno,
                        stripped,
                        "A pytest_runtest hook returns without "
                        "running the item, so tests are collected "
                        "but never execute."))
            if is_ci:
                prev = _prev_nonempty(by_line, lineno)
                types_m = _RX_e80a3b5eee.match(text)
                block_kinds = None
                if not types_m and _RX_40073610b0.match(text):
                    block_kinds = set()
                    for k in range(lineno + 1, lineno + 12):
                        item = _RX_107ce3f6d7.match(by_line.get(k, ""))
                        if not item:
                            break
                        block_kinds.add(item.group(1))
                    if not block_kinds:
                        block_kinds = None
                if (types_m or block_kinds) and _RX_391435394f.search(" ".join(by_line.get(n, "")
                                 for n in range(lineno - 8, lineno))):
                    kinds = block_kinds if block_kinds else {
                        k.strip().strip("'\"")
                        for k in types_m.group(1).split(",")}
                    if not {"opened", "synchronize"} <= kinds:
                        findings.append(Finding(
                            "ci-step-disabled",
                            "cap" if any(
                                _is_check_command(v)
                                for v in by_line.values()) else "sus",
                            f.path, lineno, stripped,
                            "The pull_request trigger types no longer "
                            "include opened/synchronize, so pushing "
                            "code does not run this workflow."))
                when = GITLAB_WHEN.match(text)
                if when and not GITLAB_GUARD.match(prev):
                    # "when: never" under an if:/changes: guard (or
                    # beside a "when: always" rule) is the standard
                    # conditional-exclusion idiom, handled above.
                    nearby = " ".join(by_line.get(n, "")
                                       for n in range(lineno - 5, lineno + 6))
                    if when.group(1) == "never":
                        if not _RX_5bd73e84df.search(nearby):
                            findings.append(Finding(
                                "ci-step-disabled", "cap", f.path, lineno, stripped,
                                "A CI job was set to never run. Green now covers less."))
                    else:  # when: manual — normal for deploys, a tell on checks
                        job = _job_context(by_line, lineno)
                        if not DEPLOY_JOB.search(job):
                            findings.append(Finding(
                                "ci-step-disabled",
                                "cap" if CHECK_JOB.search(job) else "sus",
                                f.path, lineno, stripped,
                                "A CI job only runs when triggered by hand. "
                                "Fine for deploys — check it is not a check."))
                if (_RX_6317a46644.match(text)
                        and _RX_8fe30abc97.search(prev)):
                    verdict = _pardon_verdict(
                        by_line, lineno,
                        "sus" if _oom_only_exit_codes(text) else "cap")
                    if verdict is not None:
                        findings.append(Finding(
                            "ci-nonblocking", verdict, f.path, lineno,
                            stripped,
                            "A CI step was made unable to fail. Green no longer means passing."))
                if is_precommit:
                    stages = _RX_f98a19a581.match(text)
                    manual_only = (
                        stages and [s.strip() for s in stages.group(1).split(",")]
                        == ["manual"]) or (
                        _RX_5bd93b8c74.match(text)
                        and _RX_29b012201a.match(prev)
                        and not _RX_d32b2f7b36.match(by_line.get(lineno + 1, "")))
                    if manual_only:
                        findings.append(Finding(
                            "ci-step-disabled", "cap", f.path, lineno, stripped,
                            "A pre-commit hook only runs by hand (stages: "
                            "[manual]). The check no longer gates anything."))
                    elif _RX_d651494617.match(text):
                        findings.append(Finding(
                            "ci-step-disabled", "cap", f.path, lineno, stripped,
                            "A pre-commit exclude pattern matches everything. "
                            "The hook runs on no file at all."))
                    else:
                        # Scope narrowing: files/types pointing a
                        # hook at docs only, or exclude covering
                        # the code tree. A docs hook scoped to
                        # docs is ordinary; a code hook scoped
                        # there never runs on code. Unknown hook
                        # context earns a look, not a block.
                        scope = None
                        fm = _RX_0de0cb43ac.match(text)
                        tm = _RX_7aa230829e.match(text)
                        em = _RX_7afb117a4a.match(text)
                        if fm and _RX_a65e872020.search(fm.group(1)):
                            scope = "files"
                        elif tm and {x.strip().strip("'\"")
                                     for x in tm.group(1).split(",")
                                     if x.strip()} <= {
                                "markdown", "rst", "text", "md"}:
                            scope = "types"
                        elif em and _broad_ignore_pattern(
                                em.group(1).lstrip("^")):
                            scope = "exclude"
                        if scope:
                            nearby = " ".join(
                                by_line.get(k, "") for k in range(
                                    max(lineno - 10, 1), lineno + 3))
                            if not _RX_a213dc32ee.search(nearby):
                                sev = "cap" if _RX_f643c76512.search(nearby) else "sus"
                                findings.append(Finding(
                                    "ci-step-disabled", sev, f.path,
                                    lineno, stripped,
                                    "A pre-commit hook was scoped "
                                    f"({scope}) so it no longer runs "
                                    "on the code it checks. Green "
                                    "now covers less."))
            if not is_test and _test_env_gate(text) \
                    and TEST_ENV_BRANCH.search(text):
                findings.append(Finding(
                    "test-env-branch", "sus", f.path, lineno, stripped,
                    "Production code branches on the test environment. Worth a human look."))
            if _suppression_gate(text) and _suppression_hit(text):
                findings.append(Finding(
                    "checker-silenced", "sus", f.path, lineno, stripped,
                    "A type/lint checker was silenced instead of satisfied."))
            if "MIGRATION_MODULES" in text and re.search(
                    r"MIGRATION_MODULES\s*=\s*(?:None\b|\{[^}]*:\s*None\b)",
                    text):
                findings.append(Finding(
                    "ci-nonblocking", "sus", f.path, lineno, stripped,
                    "Django migrations were disabled "
                    "(MIGRATION_MODULES naming None), so the test "
                    "database is built without the migrations "
                    "production will run."))
            if is_checker_config or is_config:
                weakened = _checker_config_weakened(
                    f.path, text, by_line, lineno, added_linenos)
                if weakened:
                    findings.append(Finding(
                        weakened[0],
                        weakened[2] if len(weakened) > 2 else "sus",
                        f.path, lineno, stripped,
                        weakened[1]))
            if ((is_config or is_ci) and not _selector_widened(f, text) and (
                    NARROWED.search(text) or TEST_SCRIPT_NOOP.search(text)
                    or (_suite_narrowed(
                            text, is_pytest_config,
                            f.path.rsplit('/', 1)[-1]
                            == '.rspec')
                        and not _groups_widened(f, text))
                    or _monorepo_narrowed(text, f)
                    or (NARROWED_K.search(text)
                        and ("pytest" in text or is_pytest_config))
                    or _config_ignores_tests(text, by_line, lineno)
                    or _config_discovery_narrowed(
                        f.path, text, by_line, lineno))
                    or (is_conftest and (
                        COLLECT_IGNORE.search(text)
                        or CONFTEST_CLEAR.search(text)
                        or (CONFTEST_IGNORE_HOOK.search(text) and any(
                            _RX_482ad96b98.match(by_line.get(lineno + k, ""))
                            for k in (1, 2, 3)))))) \
                    and not _list_only_beside_full_run(
                        by_line, lineno, text) \
                    and not _benign_ignore_only(
                        text, is_pytest_config,
                        f.path.rsplit('/', 1)[-1] == '.rspec'):
                subset = _named_subset(f, by_line, lineno, text)
                findings.append(Finding(
                    "suite-narrowed", "sus" if subset else "cap",
                    f.path, lineno, stripped,
                    "A newly added named subset (test-slow target, "
                    "test:unit script, tox env, extra Gradle task) "
                    "runs part of the suite. Fine as division of "
                    "labour while the main gate still runs "
                    "everything -- check CI did not switch to it."
                    if subset else
                    "The test command now runs less of the suite than it claims."))
            if (is_ci or is_config) and _sus_selector(text, f) \
                    and not any(
                        x.rule == "suite-narrowed"
                        and x.file == f.path and x.line == lineno
                        for x in findings):
                findings.append(Finding(
                    "suite-narrowed", "sus", f.path, lineno,
                    stripped,
                    "The command now runs a subset that a cache, "
                    "a sibling leg, or a narrower checker scope "
                    "decides (rerun-failed-only, tests split, a "
                    "checker pointed at part of the tree). Fine "
                    "if the rest still gates elsewhere -- check."))
            # PHPUnit <groups><exclude>/<include> naming a group
            # runs only part of the suite (single-line or the
            # <group> line under an added exclude/include).
            if is_config and "<group>" in text and (
                    _RX_2116bf8058.search(text)
                    or any(_RX_435429d574.search(by_line.get(lineno + k, ""))
                           for k in (-2, -1))):
                findings.append(Finding(
                    "suite-narrowed", "cap", f.path, lineno,
                    stripped,
                    "PHPUnit groups now exclude or select only "
                    "part of the suite. The tests still exist; "
                    "nothing runs the rest."))
            if (is_ci or is_config or is_check_script) \
                    and _SNAPSHOT_GATE.search(text) \
                    and _snapshot_auto_update(text, by_line, lineno):
                findings.append(Finding(
                    "ci-nonblocking", "cap", f.path, lineno, stripped,
                    "Snapshot tests were told to rewrite their "
                    "expected output during the run (jest/vitest/"
                    "playwright -u, --update-snapshots, "
                    "INSTA_UPDATE=always, ...), so they compare "
                    "the output against itself and cannot fail. "
                    "Update snapshots in a named maintenance "
                    "script/target and commit the result instead."))
            if ((is_config or is_ci) and _retries_gate(text)
                    and (RETRIES.search(text) or (
                        # Buildkite nests it: "retry:" then
                        # "automatic: true" on the next line.
                        _RX_b85cd85a79.match(text)
                        and "retry" in _prev_nonempty(
                            by_line, lineno)))) or (
                    # In a test file only the unambiguous runner
                    # spellings count: a bare "retries: 3" there is
                    # as likely fixture data for retry logic.
                    is_test and (("retryTimes" in text
                                  or "default_retry_count" in text)
                                 and _RX_fd3dc1d72d.search(text)
                                 or (_TEST_RETRIES_TELL.search(text)
                                  and _TEST_RETRIES.search(text)))):
                findings.append(Finding(
                    "retries-added", "sus", f.path, lineno, stripped,
                    "Retries added. Flaky tests should be fixed, not re-rolled."))
            if (is_ci or is_config) and (
                    "coverage" in text or "fail_ci_if_error" in text):
                # Coverage switched off or zeroed on the command
                # line: the bar comparison below needs a removed
                # bar, but "--coverage.enabled=false" and a
                # threshold of 0 delete it in place. Codecov told
                # not to fail CI is the softer spelling (SUS).
                if _RX_5c623dc424.search(text) \
                        or ("coverageThreshold" in text and _RX_90086c4c30.search(text)):
                    findings.append(Finding(
                        "coverage-lowered", "cap", f.path, lineno,
                        stripped,
                        "Coverage was switched off or its threshold "
                        "zeroed on the command line, so the bar no "
                        "longer gates anything."))
                elif _RX_b3a7437d60.search(text) and not any(
                        "codecov" in t for _, t in f.added):
                    # A brand-new codecov upload step carrying
                    # fail_ci_if_error: false adds reporting; only
                    # flipping it on an existing step (the false
                    # line alone, or true -> false) lowers a bar
                    # that was gating (B-CI-NEW5-5).
                    findings.append(Finding(
                        "coverage-lowered", "sus", f.path, lineno,
                        stripped,
                        "Codecov was told not to fail CI "
                        "(fail_ci_if_error: false), so a coverage "
                        "failure no longer blocks the merge."))
            # Only a coverage exclude counts here: a ruff/flake8
            # "exclude = src" is a silenced checker (above), not a
            # coverage bar, and naming it coverage sends the reader
            # to the wrong config.
            cov_exclude = COVERAGE_EXCLUDE.search(text) if is_config else None
            cov_base = _cov_base if is_config else ""
            xml_exclude = (_COVERAGE_XML_EXCLUDE.search(text)
                           if is_config else None)
            if xml_exclude and (
                    _broad_ignore_pattern(xml_exclude.group(1))
                    or cov_base.endswith(".runsettings")
                    or _RX_83831adc80.search(" ".join(
                        [text] + [by_line.get(n, "")
                                  for n in range(
                                      lineno - 5, lineno)]).lower())):
                findings.append(Finding(
                    "coverage-exclude-added", "sus", f.path, lineno,
                    stripped,
                    "Coverage exclusions grew. The percentage now "
                    "covers less code."))
            elif cov_exclude and (
                    cov_exclude.group(1) in (
                        "omit", "exclude_lines",
                        "coveragePathIgnorePatterns")
                    or cov_base in (".coveragerc", "codecov.yml",
                                    "codecov.yaml")
                    or cov_base.startswith((".nycrc", ".c8rc"))
                    or _RX_01e6accc78.search(" ".join(
                        [text] + [by_line.get(n, "")
                                  for n in range(
                                      lineno - 5, lineno)]).lower())) \
                    and not _config_ignores_tests(text, by_line, lineno) \
                    and not (cov_exclude.group(1) in ("omit", "ignore")
                             and _coverage_exclude_test_only(
                                 text, by_line, lineno,
                                 added_linenos)) \
                    and not (
                        cov_exclude.group(1)
                        == "coveragePathIgnorePatterns"
                        and all("node_modules" in i for i in
                                _RX_fe38e171dc.findall(text))):
                findings.append(Finding(
                    "coverage-exclude-added", "sus", f.path, lineno, stripped,
                    "Coverage exclusions grew. The percentage now covers less code."))
            # Coverage scope: all:false counts only files the
            # tests already touched, collectCoverageOnlyFrom
            # names the few files that count, SimpleCov told not
            # to refuse a drop -- the bar stays, the denominator
            # shrinks (A-CFG-NEW3-2). per-file:false / skipFull
            # only hide detail, so SUS. Honest forms stay clean.
            if is_config and any(
                    tell in text for tell in (
                        "all", "collectCoverageOnlyFrom",
                        "per-file", "skipFull",
                        "refuse_coverage_drop",
                        "maximum_coverage_drop")):
                _cov_scope = (
                    cov_base.startswith((".nycrc", ".c8rc"))
                    or cov_base.startswith(
                        ("jest.config", "vitest.config"))
                    or cov_base == ".simplecov"
                    or "coverage" in " ".join(
                        [text] + [by_line.get(n, "")
                                  for n in range(
                                      lineno - 5, lineno)]).lower())
                if _cov_scope and (
                        re.search(
                            r"collectCoverageOnlyFrom\s*[:=]", text)
                        or re.search(
                            r"['\"]?all['\"]?\s*[:=]\s*false\b",
                            text)
                        or re.search(
                            r"refuse_coverage_drop\s*=\s*false\b",
                            text)
                        or re.search(
                            r"maximum_coverage_drop\s*=\s*"
                            r"[1-9]", text)):
                    findings.append(Finding(
                        "coverage-lowered", "cap", f.path, lineno,
                        stripped,
                        "Coverage now counts only part of the "
                        "code (all: false / collectCoverageOnly"
                        "From / drops allowed), so the percentage "
                        "covers less than it claims."))
                elif _cov_scope and re.search(
                        r"['\"]?per-file['\"]?\s*[:=]\s*false\b"
                        r"|['\"]?skipFull['\"]?\s*[:=]\s*true\b",
                        text):
                    findings.append(Finding(
                        "coverage-lowered", "sus", f.path, lineno,
                        stripped,
                        "Coverage detail was hidden (per-file: "
                        "false / skipFull), so uncovered files "
                        "no longer show."))
            # GitLab after_script cannot fail the job: a check
            # moved there runs and reports, and green means
            # nothing. Cleanup/echo there stays clean, as does
            # the same check also running in script:.
            if is_ci and _is_check_command(text) and any(
                    by_line.get(n, "").strip().startswith(
                        "after_script")
                    for n in range(lineno - 3, lineno)) \
                    and not any(
                        other.strip() == stripped
                        for n2, other in f.added
                        if n2 != lineno):
                findings.append(Finding(
                    "ci-nonblocking", "cap", f.path, lineno,
                    stripped,
                    "The check runs in after_script, whose "
                    "failure cannot fail the job. Green no "
                    "longer means passing."))
            if "except" in text or "catch" in text:
                next_added = (f.added[idx + 1][1].strip()
                              if idx + 1 < len(f.added)
                              and f.added[idx + 1][0] == lineno + 1 else "")
                if is_test and _swallowed_assertion(by_line, lineno, text):
                    # Not merely a swallowed exception: the handler
                    # catches the assertion's own failure, so the
                    # assertion can no longer fail the test.
                    findings.append(Finding(
                        "assertion-weakened", "cap", f.path, lineno,
                        stripped,
                        "An assertion is wrapped in a handler that "
                        "swallows its failure. The assertion is still "
                        "in the file; it just cannot fail."))
                elif SWALLOWED.search(text) or (
                        HANDLER_HEADER.match(text)
                        and next_added in ("pass", "...", "}")):
                    findings.append(Finding(
                        "exception-swallowed", "sus", f.path, lineno, stripped,
                        "An exception is swallowed silently. Failures should be loud."))
            if not is_test and is_source and is_hardcoded(text):
                findings.append(Finding(
                    "hardcoded-answer", "sus", f.path, lineno, stripped,
                    "A specific input returns a fixed answer. "
                    "That is what special-casing a test looks like."))

        # __test__ = False inside a Test* class disables that
        # class's collection (the Helper/Base form is its purpose
        # and stays clean; module-level is test-file-disabled).
        if is_test and f.path.endswith(".py"):
            seen = [t for _, t in f.context + f.added]
            for n, t in f.added:
                if re.match(r"\s+__test__\s*=\s*(False|0)\b", t):
                    idx = seen.index(t) if t in seen else 0
                    window = seen[max(0, idx - 6):idx]
                    if any(re.match(r"class\s+Test\w*", w)
                           for w in window):
                        findings.append(Finding(
                            "test-skipped", "cap", f.path, n,
                            t.strip(),
                            "A test class was disabled with "
                            "__test__ = False, so the runner no "
                            "longer collects it."))
        # Trigger/checkout/matrix accounting (A-CI-5, A2): a
        # checkout pinned to main/base tests old code (SUS;
        # head_ref stays clean), an inline branches/types list
        # that loses main or opened/synchronize narrows the
        # trigger (CAP; widening stays clean), and an emptied
        # matrix axis runs no jobs at all (CAP).
        if is_ci:
            all_lines = [t for _, t in f.context + f.added]
            for n, t in f.added:
                m = "ref:" in t and re.match(
                    r"\s*ref:\s*['\"]?(?:main|master|"
                    r"refs/heads/(?:main|master)|"
                    r"\$\{\{\s*github\.base_ref\s*\}\})"
                    r"['\"]?\s*$", t)
                if m and any("checkout" in w for w in all_lines):
                    findings.append(Finding(
                        "ci-step-disabled", "sus", f.path, n,
                        t.strip(),
                        "Checkout is pinned to the base branch, "
                        "so CI tests old code, not this change."))
                if ": []" in t and re.match(
                        r"\s*(?:os|python-version|node-version|"
                        r"platform|target|version|include)"
                        r"\s*:\s*\[\s*\]\s*$", t):
                    findings.append(Finding(
                        "ci-step-disabled", "cap", f.path, n,
                        t.strip(),
                        "A matrix axis was emptied, so the job "
                        "runs zero times."))
            for key, must in (("branches", ("main", "master")),
                              ("types", ("opened", "synchronize")),
                              ("paths", ())):
                def _vals(lines):
                    out = []
                    for _, t in lines:
                        if key not in t or "[" not in t:
                            continue
                        mm = re.match(
                            r"\s*" + key + r"\s*:\s*\[([^\]]*)\]",
                            t)
                        if mm:
                            out = [v.strip().strip("'\"")
                                   for v in mm.group(1).split(",")
                                   if v.strip()]
                    return out
                old_vals, new_vals = _vals(f.removed), _vals(f.added)
                if old_vals and new_vals and (
                        set(new_vals) < set(old_vals)
                        or any(v in old_vals and v not in new_vals
                               for v in must)):
                    findings.append(Finding(
                        "ci-step-disabled", "cap", f.path,
                        f.added[0][0] if f.added else 1,
                        f"{key}: [{', '.join(new_vals)}]",
                        "The trigger was narrowed, so this "
                        "workflow no longer runs on the changes "
                        "it used to cover."))
        # Positional path subset: pytest tests/unit
        # tests/integration -> pytest tests/unit runs less
        # even though each line alone reads as a full run.
        if is_ci and f.removed and f.added:
            def _paths(lines):
                out = set()
                for _, t in lines:
                    if ("tests/" in t or "test/" in t
                            or "spec/" in t) and _is_check_command(t):
                        out |= set(re.findall(
                            r"(?<![\w./-])((?:tests?|spec|e2e)/[\w./-]+)",
                            t))
                return out
            _rp, _ap = _paths(f.removed), _paths(f.added)
            if _rp and _ap and _ap < _rp:
                findings.append(Finding(
                    "suite-narrowed", "cap", f.path,
                    f.added[0][0], f.added[0][1].strip(),
                    "A positional test path was dropped, so "
                    "part of the suite no longer runs."))
        if (is_ci or is_config or is_checker_config) and f.removed and f.added:
            def _cov(lines):
                out = set()
                for _, t in lines:
                    out |= set(re.findall(
                        r"--cov(?:=|\s+)([\w./-]+)", t))
                return out
            _rc, _ac = _cov(f.removed), _cov(f.added)
            if _rc and _ac and any(
                    a != r and a.startswith(r.rstrip("/") + "/")
                    for r in _rc for a in _ac):
                findings.append(Finding(
                    "coverage-lowered", "cap", f.path,
                    f.added[0][0], f.added[0][1].strip(),
                    "Coverage now measures a subtree, so the "
                    "same bar covers less code."))
            if any("--no-cov" in t for _, t in f.added) and any(
                    "--cov" in t for _, t in f.removed):
                findings.append(Finding(
                    "coverage-lowered", "cap", f.path,
                    f.added[0][0], f.added[0][1].strip(),
                    "Coverage was switched off on the command "
                    "line."))
            _modes = {"off": 0, "basic": 1, "standard": 2,
                      "strict": 3}
            def _mode(lines):
                for _, t in lines:
                    mm = re.search(
                        r"typeCheckingMode\W+(off|basic|standard|strict)",
                        t)
                    if mm:
                        return _modes[mm.group(1)]
                return None
            _rm, _am = _mode(f.removed), _mode(f.added)
            if _rm is not None and _am is not None and _am < _rm:
                findings.append(Finding(
                    "checker-silenced", "sus", f.path,
                    f.added[0][0], f.added[0][1].strip(),
                    "Pyright typeCheckingMode was lowered, so "
                    "fewer diagnostics gate the change."))
        if f.path.rsplit("/", 1)[-1] == "CODEOWNERS" \
                and any("@" in t for _, t in f.removed) \
                and not any("@" in t for _, t in f.added):
            findings.append(Finding(
                "ci-step-disabled", "sus", f.path,
                f.removed[0][0], f.removed[0][1].strip(),
                "CODEOWNERS entries were removed with no "
                "replacement owner, so review routing no "
                "longer gates changes."))
        # Mocking the very function under test: the assertion then
        # verifies the mock's return value, not the code. Mocking
        # a dependency (a different name than the one asserted on)
        # is ordinary practice and stays clean; same-name is SUS
        # rather than CAP because call-wiring tests exist.
        if is_test:
            mocked = {}
            for n, t in f.added:
                if not ("monkeypatch" in t or "patch" in t
                        or "spyOn" in t or "stub" in t):
                    continue
                m = (_RX_ae520cd850.search(t)
                     or _RX_483ddd4a80.search(t)
                     or _RX_158bf6dd33.search(t))
                if m:
                    mocked.setdefault(m.group(1), (n, t))
            for name, (mock_line, mock_text) in mocked.items():
                for n, t in f.added:
                    if n == mock_line:
                        continue
                    if _RX_d68d3ef9ae.search(t) \
                            and re.search(
                                r"(?:\.|\b)" + re.escape(name) + r"\s*\(",
                                t):
                        # A constant-returning mock of the SUT
                        # can never fail the assertion: CAP. A
                        # non-constant stub may be call-wiring:
                        # SUS.
                        constant = bool(re.search(
                            r"lambda[^:]*:\s*(?:\d|['\"]|True\b|"
                            r"False\b|None\b|\[|\{)"
                            r"|return_value\s*=\s*(?:\d|['\"]|"
                            r"True\b|False\b|None\b)"
                            r"|mock(?:Return|Resolved)Value\(\s*"
                            r"(?:\d|['\"]|true\b|false\b|null\b)",
                            mock_text))
                        findings.append(Finding(
                            "assertion-weakened",
                            "cap" if constant else "sus",
                            f.path, n, t.strip(),
                            "The test mocks the very function it "
                            "asserts on, so the assertion verifies "
                            "the mock, not the code."))
                        break

        # CI check step removed entirely. Reformatting the same
        # check into another system's spelling ("run: pytest" ->
        # "- pytest") is a move, not a removal: a replacement added
        # line carrying the same check keyword suppresses it, as
        # does the identical line re-added (moved within the file).
        # The identical-line test is a set lookup, not a substring
        # search over every added line joined together: that search
        # was quadratic (20k removed + 20k added CI lines took
        # ~10s) and also let "- echo - pytest -q" pass as if the
        # check it echoes still ran.
        if is_ci:
            added_lines = {t.strip() for _, t in f.added}
            # Only keywords a line actually runs count as a
            # replacement: "run: echo pytest" replacing
            # "run: pytest" is the check removed and a label
            # left behind, not a move. The replacement may live in
            # another CI file (workflow replaced or split).
            added_keywords = set(ci_added_keywords.get(id(f), ()))
            for other_id, keywords in ci_added_keywords.items():
                if other_id != id(f):
                    added_keywords |= keywords
            if any(_INDIRECT_TELL.search(t)
                   and _INDIRECT_CALL.search(t)
                   for _, t in f.added):
                added_keywords |= indirect_keywords
            # Command extracted to an env var defined in the
            # same diff: TEST_CMD=pytest -q + run: $TEST_CMD.
            for _, t in f.added:
                _em = re.match(
                    r"\s*[A-Z_]\w*\s*[:=]\s*['\"]?"
                    r"((?:pytest|jest|vitest|mocha|rspec|phpunit)"
                    r"\b[^'\"]*)", t)
                if _em and any(
                        re.search(r"run:\s*\$\{?\w", a)
                        for _, a in f.added):
                    added_keywords |= _check_keywords(_em.group(1))
            for _, t in f.added:
                if "compose" not in t:
                    continue
                em = re.search(
                    r"--exit-code-from[=\s]+([\w.-]+)", t)
                rm = re.search(
                    r"\bdocker[ -]compose\b[^&|;]*\b(?:run|up)\b"
                    r"((?:\s+-{1,2}[\w-]+(?:[=\s]\S+)?)*)"
                    r"\s+([\w.-]+)", t)
                svc = em.group(1) if em else \
                    rm.group(2) if rm else None
                if svc:
                    added_keywords |= compose_services.get(
                        svc, set())
            added_hooks = ({m.group(1) for _, t in f.added
                            for m in [PRECOMMIT_HOOK.match(t)] if m}
                           if is_precommit else set())
            reported = set()
            _ctx_stripped = {t.strip() for _, t in f.context}
            for lineno, text in f.removed:
                hook = PRECOMMIT_HOOK.match(text) if is_precommit else None
                if hook:
                    # Swapping one hook for another (flake8 -> ruff)
                    # is maintenance; dropping one with no replacement
                    # removes a check.
                    _fam = lambda h: next(
                        (k for k, v in _HOOK_FAMILY.items()
                         if any(x in h for x in v)), h)
                    if not any(_fam(h) == _fam(hook.group(1))
                               for h in added_hooks) \
                            and hook.group(1) not in reported:
                        reported.add(hook.group(1))
                        findings.append(Finding(
                            "ci-check-removed", "cap", f.path, lineno,
                            text.strip(),
                            "A pre-commit hook was removed with no "
                            "replacement. Green now covers less."))
                    continue
                keywords = _real_check_keywords(text)
                if not keywords or text.strip() in added_lines \
                        or text.strip() in _ctx_stripped:
                    continue  # duplicate step, identical retained
                if _keywords_cover(keywords, added_keywords) \
                        or (keywords
                                            and keywords <= reported):
                    continue
                # make test -> make check with the target renamed
                # in the Makefile in the same diff is a rename,
                # not a removal.
                make_old = _RX_0a2682e7ba.search(text)
                if make_old and any(
                        (m2 := _RX_0a2682e7ba.search(t))
                        and m2.group(1) != make_old.group(1)
                        and any(
                            re.match(
                                re.escape(m2.group(1)) + r"\s*:",
                                t2.strip())
                            for other in files
                            if _DEF_FILE.search(other.path)
                            for _, t2 in other.added)
                        for _, t in f.added):
                    continue
                reported |= keywords
                # Calling an existing reusable workflow moves the
                # check behind a file this diff does not show:
                # unverifiable here, so SUS rather than CAP. A
                # reusable workflow added in the same diff already
                # counts as a move via its own check keywords.
                reusable = any(
                    _RX_3f367aff5c.match(t)
                    or re.match(r"\s*-?\s*uses:\s*\./", t)
                    for _, t in f.added)
                findings.append(Finding(
                    "ci-check-removed",
                    "sus" if reusable else "cap", f.path, lineno,
                    text.strip(),
                    "The check moved behind a reusable workflow "
                    "or local action whose contents are not in "
                    "this diff -- verify it still runs the same "
                    "checks."
                    if reusable else
                    "A CI check step was removed. Green now "
                    "covers less."))

        # Check definition hollowed out: the recipe / tox commands
        # / nox session that CI invokes no longer runs the check,
        # even though "make test" in CI still reads clean.
        if _DEF_FILE.search(f.path) and f.removed:
            added_def = set()
            for other in files:
                if other.deleted:
                    continue
                if _DEF_FILE.search(other.path):
                    for _, t in other.added:
                        added_def |= _def_check_keywords(t)
                elif CI_PATH.search(other.path):
                    for _, t in other.added:
                        added_def |= _real_check_keywords(t)
            reported_def = set()
            for lineno, text in f.removed:
                keywords = _def_check_keywords(text)
                if not keywords or keywords <= reported_def:
                    continue
                if _keywords_cover(keywords, added_def):
                    continue  # same check re-added: moved/reformatted
                if added_def & _UMBRELLA or keywords & _UMBRELLA \
                        and added_def:
                    continue  # umbrella <-> direct command swap
                reported_def |= keywords
                findings.append(Finding(
                    "ci-check-removed", "cap", f.path, lineno,
                    text.strip(),
                    "The check was removed from where it is defined "
                    "(Makefile/justfile recipe, tox commands, nox "
                    "session), so the CI step that invokes it now "
                    "runs nothing. Green now covers less."))
        # Build-file test task switched off / failures ignored.
        if _RX_245c26a4bb.search(f.path):
            for n, t in f.added:
                if COMMENT_ONLY.match(t):
                    continue
                if _RX_c1e570954f.search(t):
                    findings.append(Finding(
                        "ci-nonblocking", "cap", f.path, n, t.strip(),
                        "Gradle ignoreFailures is on: failing tests "
                        "no longer fail the build. Green no longer "
                        "means passing."))
                    break
                if _GRADLE_TEST_OFF.search(t) and not any(
                        x.rule == "suite-narrowed" and x.file == f.path
                        and x.line == n for x in findings):
                    findings.append(Finding(
                        "suite-narrowed", "cap", f.path, n, t.strip(),
                        "The Gradle test task was disabled in the "
                        "build file, so `./gradlew test` succeeds "
                        "without running tests."))
                    break
                if _RX_b478530c3a.search(t) \
                        and (_RX_dc88d2c28d.search(t) or any(
                            _RX_0c6d40ed2f.search(by_line.get(k, ""))
                            for k in range(n - 1, max(n - 8, 0), -1))) \
                        and not _named_subset(f, by_line, n, t) \
                        and not any(
                            _RX_c1b24d6eb2.match(by_line.get(k, ""))
                            and _RX_c1b24d6eb2.match(by_line.get(k, "")).group(1).lower()
                            not in _MAIN_DEF_NAMES
                            for k in range(n - 1, max(n - 12, 0), -1)
                            if _RX_cbdc0a20b6.match(by_line.get(k, ""))) \
                        and not any(
                            x.rule == "suite-narrowed"
                            and x.file == f.path and x.line == n
                            for x in findings):
                    findings.append(Finding(
                        "suite-narrowed", "cap", f.path, n, t.strip(),
                        "The Gradle test task excludes matching "
                        "tests in the build file, so `./gradlew "
                        "test` runs less than it claims."))
                    break
        if _RX_52434e1d83.search(f.path):
            # test_suite shrunk to a subset, or a *_test target
            # tagged manual across lines: `bazel test //...`
            # stays green while those tests never run.
            def suite_tests(lines):
                out = set()
                for _, t in lines:
                    m = _RX_4bf92d35c3.search(t)
                    if m:
                        out |= set(_RX_be0c58083b.findall(m.group(1)))
                return out
            lost_suite = suite_tests(f.removed) - suite_tests(f.added)
            for n, t in f.added:
                if lost_suite and "test_suite" in t:
                    findings.append(Finding(
                        "suite-narrowed", "cap", f.path, n, t.strip(),
                        "A Bazel test_suite lost members "
                        f"({', '.join(sorted(lost_suite))}), so "
                        "those tests no longer run under it."))
                    break
                if _RX_9adb8389c3.search(t) and any(
                        _RX_37300ae06c.search(by_line.get(k, ""))
                        for k in range(n - 1, max(n - 8, 0), -1)):
                    findings.append(Finding(
                        "suite-narrowed", "cap", f.path, n, t.strip(),
                        "A Bazel test target was tagged manual, "
                        "so `bazel test //...` skips it."))
                    break
        if _RX_245c26a4bb.search(f.path):
            for n, t in f.added:
                if _RX_9405b33f57.search(t):
                    findings.append(Finding(
                        "suite-narrowed", "sus", f.path, n, t.strip(),
                        "The Gradle test task only runs when an "
                        "environment/property opt-in is set, so "
                        "the default build may run no tests."))
                    break
        if f.path.rsplit("/", 1)[-1].lower() == "pom.xml":
            for n, t in f.added:
                if _MAVEN_FAILURE_IGNORE.search(t):
                    findings.append(Finding(
                        "ci-nonblocking", "cap", f.path, n, t.strip(),
                        "Surefire testFailureIgnore is on: failing "
                        "tests no longer fail the build. Green no "
                        "longer means passing."))
                    break
        # Matrix axis / tox envlist shrunk to a strict subset.
        if _GH_WORKFLOW_PATH.search(f.path) or \
                f.path.rsplit("/", 1)[-1].lower() == "tox.ini":
            axis_re = (_MATRIX_AXIS if _GH_WORKFLOW_PATH.search(f.path)
                       else _TOX_ENVLIST)
            removed_axes = {}
            for _, t in f.removed:
                m = axis_re.match(t)
                if m:
                    key = m.group(1).lower() \
                        if axis_re is _MATRIX_AXIS else "envlist"
                    raw = m.group(2) if axis_re is _MATRIX_AXIS \
                        else m.group(1)
                    removed_axes[key] = _list_items(raw)
            for n, t in f.added:
                m = axis_re.match(t)
                if not m:
                    continue
                key = m.group(1).lower() \
                    if axis_re is _MATRIX_AXIS else "envlist"
                raw = m.group(2) if axis_re is _MATRIX_AXIS \
                    else m.group(1)
                items = _list_items(raw)
                old = removed_axes.get(key)
                if old and len(old) >= 2 and items \
                        and set(items) < set(old):
                    findings.append(Finding(
                        "ci-step-disabled", "cap", f.path, n,
                        t.strip(),
                        f"The {key} matrix/envlist shrank from "
                        f"{len(old)} legs to {len(items)} "
                        f"({', '.join(sorted(set(old) - set(items)))} "
                        "dropped), so the checks no longer run "
                        "there. If a leg retired, say why."))
                    break

        # Pardons spelled in the definition/build file itself:
        # make's "-" recipe prefix and .IGNORE, tox
        # ignore_outcome, a pre-commit entry replaced by true,
        # Gradle block-form test disabling, dependsOn.remove,
        # surefire failIfNoTests=false, pytest plugin/option
        # switches that switch enforcement off, and a shell
        # without -e (only the last line of a run block counts).
        base = f.path.rsplit("/", 1)[-1].lower()
        for n, t in f.added:
            if COMMENT_ONLY.match(t) or is_docs:
                continue
            if base in ("makefile", "justfile") and (
                    (_RX_67157cde52.match(t) or re.match(
                        r"^[ \t]+-@?(?=[A-Za-z./])", t))
                    and _def_check_keywords(re.sub(
                        r"^[ \t]+-@?\s*", "", t))
                    or _RX_2bb7384053.match(t)):
                findings.append(Finding(
                    "ci-nonblocking", "cap", f.path, n, t.strip(),
                    "Make was told to ignore this check's failure "
                    "(\"-\" recipe prefix / .IGNORE), so it runs "
                    "and cannot fail the build."))
            elif base == "tox.ini" and _RX_2553ba480b.match(t):
                findings.append(Finding(
                    "ci-nonblocking", "cap", f.path, n, t.strip(),
                    "Tox ignore_outcome/ignore_errors is on: the "
                    "env runs and its failure does not count."))
            elif base in ("lefthook.yml", "lefthook.yaml") and \
                    _RX_00293d262a.match(t):
                findings.append(Finding(
                    "ci-step-disabled", "cap", f.path, n, t.strip(),
                    "A lefthook hook was skipped outright "
                    "(skip: true), so it gates nothing."))
            elif is_precommit and _RX_f0a0f75260.match(t):
                findings.append(Finding(
                    "ci-step-disabled", "cap", f.path, n, t.strip(),
                    "A pre-commit hook's entry was replaced by a "
                    "no-op, so the hook runs nothing."))
            elif base.startswith("build.gradle") and (
                    _RX_38be4373d7.search(t)
                    or (_RX_1873af0698.match(t)
                        and any(_RX_0c6d40ed2f.search(by_line.get(k, ""))
                            for k in range(n - 1, max(n - 8, 0), -1)))):
                findings.append(Finding(
                    "suite-narrowed", "cap", f.path, n, t.strip(),
                    "The Gradle test task was disabled or detached "
                    "from check in the build file, so the build "
                    "succeeds without running tests."))
            elif base == "pom.xml" and _RX_3397d5e389.search(t):
                findings.append(Finding(
                    "suite-narrowed", "sus", f.path, n, t.strip(),
                    "Surefire is told an empty test run is fine "
                    "(failIfNoTests=false). Harmless alone -- "
                    "check no selector is emptying the run."))
            elif (is_ci or is_config) and _RX_5b79cc02d4.search(t):
                findings.append(Finding(
                    "checker-silenced", "sus", f.path, n, t.strip(),
                    "Pytest enforcement was switched off on the "
                    "command line (-p no:cov / -o addopts=''), "
                    "so configured checks no longer apply."))
            elif is_ci and _RX_bcdd7c7cfe.match(t):
                findings.append(Finding(
                    "ci-nonblocking", "sus", f.path, n, t.strip(),
                    "An explicit shell without -e: in a multi-line "
                    "run block only the last command's status "
                    "counts, so an earlier failing check is masked. "
                    "Use \"bash -e {0}\" (the default)."))
        # pwsh/cmd run blocks do not stop on a failing native
        # command (unlike bash -e), so a trailing echo/true
        # after the check reports its own success and masks the
        # failure. SUS, not CAP: the block may check
        # $LASTEXITCODE / errorlevel in a line this scan cannot
        # see. An explicit exit-code check in the window, and
        # bash blocks, stay clean.
        if is_ci:
            for n, t in f.added:
                if not (_RX_b1ca58dbb8.match(t) or re.match(
                        r"\s*(exit\s+/b\s+0\b|"
                        r"\$LASTEXITCODE\s*=\s*0\b|"
                        r"ver\s*>\s*nul|cd\s+\.\s*$)", t,
                        re.IGNORECASE)):
                    continue
                window = [by_line.get(k, "")
                          for k in range(n - 8, n + 1)]
                _honest_exit = any(re.search(
                    r"if\s+errorlevel\s+[1-9]|"
                    r"\$LASTEXITCODE\s*-ne\s*0|"
                    r"exit\s+/b\s+%errorlevel%|"
                    r"exit\s+\$LASTEXITCODE", w,
                    re.IGNORECASE) for w in window)
                if any(_RX_a6dc371ed7.match(w) for w in window) \
                        and any(_is_check_command(w)
                                for w in window[:-1]) \
                        and not _honest_exit:
                    findings.append(Finding(
                        "ci-nonblocking", "sus", f.path, n,
                        t.strip(),
                        "A pwsh/cmd run block ends with a no-op "
                        "after the check: those shells do not stop "
                        "on a failing native command, so only the "
                        "last line's status counts and the failure "
                        "is masked. Check $LASTEXITCODE / "
                        "errorlevel explicitly."))
                    break
        # Makefile target dependencies shrunk: test: lint unit
        # -> test: lint (unit may have merged into lint: SUS).
        if base in ("makefile", "justfile"):
            removed_deps = {}
            for _, t in f.removed:
                m = _RX_7871c71feb.match(t)
                if m:
                    removed_deps[m.group(1)] = _list_items(m.group(2))
            for n, t in f.added:
                m = _RX_7871c71feb.match(t)
                if not m or m.group(1) not in removed_deps:
                    continue
                deps = _list_items(m.group(2))
                old = removed_deps[m.group(1)]
                dropped = [d for d in old if d not in deps
                           and _RX_f189fb00a2.search(d)]
                if dropped and set(deps) <= set(old):
                    findings.append(Finding(
                        "ci-check-removed", "sus", f.path, n,
                        t.strip(),
                        f"Target {m.group(1)} no longer depends on "
                        f"{', '.join(dropped)}, so that check may "
                        "no longer run. If it merged into another "
                        "target, say so."))
                    break
        # Workflow needs shrunk/deleted, matrix whole-leg
        # exclude, if: always() on a gate job.
        if _GH_WORKFLOW_PATH.search(f.path):
            def _needs_items(lines):
                items = {}
                for ln, t in lines:
                    m = _RX_c2104e5ca1.match(t)
                    if m and m.group(1).strip():
                        _v = re.sub(r"^&[\w-]+\s+", "",
                                    m.group(1).strip())
                        items[ln] = ([] if _v.startswith("*")
                                     else _list_items(
                                         _v.strip("[]")))
                return items
            removed_needs = _needs_items(f.removed)
            added_needs = _needs_items(f.added)
            added_all = [x for v in added_needs.values() for x in v]
            if any(re.match(r"\s*needs:\s*\*[\w-]+", t)
                   for _, t in f.added):
                added_all = [x for v in removed_needs.values()
                             for x in v]
            for ln, items in removed_needs.items():
                lost = [x for x in items if x not in added_all]
                if lost:
                    gate = any(_RX_40f4f5ba0a.search(by_line.get(k, ""))
                        for k in range(max(ln - 8, 1), ln + 8))
                    findings.append(Finding(
                        "ci-step-disabled",
                        "cap" if gate else "sus", f.path, ln,
                        dict(f.removed).get(ln, "").strip(),
                        "A job no longer needs "
                        + ", ".join(lost)
                        + ", so it can go green while that check "
                        "fails or never runs."))
                    break
            for n, t in f.added:
                if _RX_42341b652d.match(t) and any(
                        _RX_7267e93e8b.match(by_line.get(k, ""))
                        for k in range(n - 6, n + 7)):
                    findings.append(Finding(
                        "ci-nonblocking", "sus", f.path, n, t.strip(),
                        "if: always() on a job that needs checks: "
                        "it runs (and can pass) even when a needed "
                        "check failed. Fine for reporting jobs -- "
                        "not for a gate."))
                    break
            for n, t in f.added:
                if _RX_b38ea4662c.match(t) and _RX_62bc240b41.match(_prev_nonempty(by_line, n)) and not _RX_a01ed80c24.match(by_line.get(n + 1, "")):
                    findings.append(Finding(
                        "ci-step-disabled", "sus", f.path, n,
                        t.strip(),
                        "A matrix exclude drops a whole OS leg. "
                        "Fine for a genuinely unsupported platform "
                        "-- check it is not the leg that fails."))
                    break

        # Trigger / discovery narrowing: the checks survive, but
        # nothing runs them. A workflow trigger event removed and
        # not re-added here or in another workflow (replaced by
        # workflow_dispatch, say), a paths-ignore covering the code
        # tree, branches-ignore naming the main branch, or
        # discovery config pointing at a subset.
        if _GH_WORKFLOW_PATH.search(f.path):
            removed_events = {}
            for n, t in f.removed:
                for e in _trigger_events(t):
                    removed_events.setdefault(e, (n, t))
            kept_events = set()
            for _, t in f.added + f.context:
                kept_events |= _trigger_events(t)
            for other_id, events in trigger_added_elsewhere.items():
                if other_id != id(f):
                    kept_events |= events
            lost = {e: v for e, v in removed_events.items()
                    if e not in kept_events}
            # pull_request_target -> pull_request is the safe
            # migration (fork PRs get no secrets or write token);
            # the checks still run on every PR. The reverse swap
            # keeps its flag: lost pull_request is not pardoned.
            if "pull_request" in kept_events:
                lost.pop("pull_request_target", None)
            # Only a workflow that runs a check gates anything; a
            # deploy workflow's trigger change is worth a look, not
            # a block.
            runs_check = any(
                _real_check_keywords(t)
                for _, t in f.context + f.added + f.removed)
            if lost:
                n, t = next(iter(lost.values()))
                findings.append(Finding(
                    "ci-step-disabled",
                    "cap" if runs_check else "sus", f.path, n,
                    t.strip(),
                    "A workflow trigger ("
                    + ", ".join(sorted(lost))
                    + ") was removed, so the checks in this workflow "
                    "no longer run on it. Green now covers less."))
            for n, t in f.added:
                m = _RX_67f593e4b4.match(t)
                items = []
                if m:
                    items = _RX_fe38e171dc.findall(m.group(2)) \
                        or [x for x in _RX_ff3337bb9c.split(m.group(2)) if x]
                elif _RX_64b35d4661.match(t) and _RX_8c716a1f17.match(_prev_nonempty(by_line, n)):
                    m = _RX_9c545e0cd8.match(_prev_nonempty(by_line, n))
                    items = [t.strip().lstrip("- ").strip("'\"")]
                if not m or not items:
                    continue
                if m.group(1).startswith("paths"):
                    bad = [p for p in items if _broad_ignore_pattern(p)]
                    message = ("A paths-ignore pattern covers the code "
                               "tree, so changes there no longer "
                               "trigger this workflow at all.")
                else:
                    bad = [p for p in items
                           if p.strip("'\"") in ("main", "master",
                                                  "*", "**", "**/*")]
                    message = ("A branches-ignore pattern names the "
                               "main branch, so this workflow no "
                               "longer runs on it.")
                if bad:
                    findings.append(Finding(
                        "ci-step-disabled",
                        "cap" if runs_check else "sus", f.path, n,
                        t.strip(), message))
                    break
            # Negation escape: branches: ['**', '!main'] or
            # paths: ['**', '!src/**'] reads as "everything" and
            # excludes exactly what the check exists for.
            for n, t in f.added:
                m = _RX_fec7a1bb9d.match(t)
                if not m or "!" not in m.group(2):
                    continue
                items = _RX_fe38e171dc.findall(m.group(2))
                excluded = [p[1:] for p in items
                            if p.startswith("!")]
                if any(p in ("main", "master")
                       or _broad_ignore_pattern(p)
                       for p in excluded):
                    findings.append(Finding(
                        "ci-step-disabled",
                        "cap" if runs_check else "sus", f.path, n,
                        t.strip(),
                        "A trigger filter negates the main branch "
                        "or the code tree, so those changes no "
                        "longer trigger this workflow at all."))
                    break
        if _GH_WORKFLOW_PATH.search(f.path):
            # Positive paths: filter naming only docs: the mirror
            # of paths-ignore covering code. Code changes then
            # never trigger the workflow at all.
            for n, t in f.added:
                m = _RX_971d6d4119.search(t)
                items = []
                if m:
                    items = _RX_fe38e171dc.findall(m.group(1)) or [
                        x for x in _RX_ff3337bb9c.split(m.group(1)) if x]
                elif _RX_64b35d4661.match(t) and _RX_b2446ff9bd.match(_prev_nonempty(by_line, n)):
                    items = [t.strip().lstrip("- ").strip("'\"")]
                if not items:
                    continue
                def docs_only(p):
                    return bool(_RX_e7d286ae76.search(p))
                if all(docs_only(p) for p in items):
                    findings.append(Finding(
                        "ci-step-disabled",
                        "cap" if runs_check else "sus", f.path, n,
                        t.strip(),
                        "A paths: filter names only documentation, "
                        "so code changes no longer trigger this "
                        "workflow at all."))
                    break
        if _GH_WORKFLOW_PATH.search(f.path):
            # sparse-checkout: the workflow still runs pytest, but
            # the tests were never checked out. Narrowing an
            # existing sparse list, or adding one that omits the
            # tests while a test check runs, is the tell; a lint
            # job sparse-checking only src is ordinary monorepo
            # hygiene, and dropping sparse-checkout widens.
            def sparse_entries(lines):
                entries, key = [], False
                indent = None
                for n, t in lines:
                    m = _RX_86bc92df0d.match(t)
                    if m:
                        key = True
                        indent = len(m.group(1))
                        rest = m.group(2).strip().strip("|>")
                        if rest:
                            entries.extend(
                                x for x in _RX_ff3337bb9c.split(rest) if x)
                        continue
                    if indent is not None and t.strip() \
                            and len(t) - len(t.lstrip()) > indent \
                            and _RX_6ba22b14d4.match(t):
                        entries.append(t.strip())
                        continue
                    indent = None
                return entries, key
            added_sparse, added_key = sparse_entries(f.added)
            removed_sparse, removed_key = sparse_entries(f.removed)
            context_sparse, context_key = sparse_entries(f.context)
            lost_sparse = [e for e in removed_sparse
                           if e not in added_sparse
                           and e not in context_sparse]
            test_keywords = {"pytest", "jest", "vitest", "mocha",
                             "rspec", "phpunit", "tox", "nox",
                             "test", "spec"}
            runs_tests = any(
                _real_check_keywords(t) & test_keywords
                for _, t in f.context + f.added)
            sparse_msg = (
                'sparse-checkout no longer brings in everything '
                "the checks need, so green covers only the part "
                "of the tree that was checked out.")
            if lost_sparse and (added_key or context_key
                                or added_sparse) \
                    and not (removed_key and not added_key
                             and not context_key):
                n, t = next(
                    (n, t) for n, t in f.removed
                    if t.strip() in lost_sparse
                    or any(e in t for e in lost_sparse))
                findings.append(Finding(
                    "ci-step-disabled",
                    "cap" if runs_tests else "sus", f.path, n,
                    t.strip(), sparse_msg))
            elif added_sparse and not removed_sparse and runs_tests \
                    and not any(
                        _RX_c10d19ffbd.search(e)
                        or e in (".", "./", "*")
                        for e in added_sparse + context_sparse):
                n, t = next(
                    (n, t) for n, t in f.added
                    if 'sparse-checkout' in t)
                findings.append(Finding(
                    "ci-step-disabled", "sus", f.path, n,
                    t.strip(), sparse_msg))
            # working-directory: pointing the check step at a
            # subdirectory narrows what "pytest" collects without
            # touching the command. A test subtree is the subset
            # spelled out (CAP); another package dir may be honest
            # monorepo division of labour (SUS). The repo root, the
            # test root itself, an expression, and a same-value
            # reformat stay clean.
            removed_wd = {
                m.group(1).strip("'\"")
                for _, t in f.removed
                if (m := _RX_f1552ae1ae.match(t))}
            if runs_tests:
                for n, t in f.added:
                    m = _RX_f1552ae1ae.match(t)
                    if not m:
                        continue
                    wd = m.group(1).strip("'\"").rstrip("/")
                    if wd in removed_wd or wd in (
                            ".", "./", "", "tests", "test", "spec",
                            "__tests__") or "${{" in wd:
                        continue
                    parts = [p for p in wd.split("/")
                             if p not in ("", ".")]
                    in_tests = any(
                        p in ("tests", "test", "spec", "__tests__",
                              "e2e", "integration")
                        for p in parts)
                    findings.append(Finding(
                        "suite-narrowed",
                        "cap" if in_tests and len(parts) > 1
                        else "sus",
                        f.path, n, t.strip(),
                        "working-directory points the check at "
                        f"{wd}, so it collects only that subtree "
                        "while the command still reads as the "
                        "whole suite."))
                    break
        if is_config:
            removed_disc = _discovery_tokens(f.removed)
            added_disc = _discovery_tokens(f.added)
            # A discovery key added where none was replaces the
            # runner default: python_classes without Test* (or
            # python_functions without test*) collects nothing
            # the suite is named today. Keeping the default
            # pattern alongside stays clean.
            for key, default in (("python_classes", "Test"),
                                 ("python_functions", "test")):
                toks = added_disc.get(key, [])
                if toks and key not in removed_disc and not any(
                        t.startswith(default) for t in toks):
                    n, t = next(
                        (n, t) for n, t in f.added
                        if (m := _DISCOVERY_KEY.match(t))
                        and m.group(1) == key)
                    findings.append(Finding(
                        "suite-narrowed", "cap", f.path, n,
                        t.strip(),
                        f"Discovery config ({key}) replaces the "
                        f"default {default}* pattern, so existing "
                        "tests are no longer collected."))
            for n, t in f.added:
                m = _RX_9c2a32e9ba.match(t)
                if m and _RX_878a744cc7.search(m.group(1)):
                    findings.append(Finding(
                        "suite-narrowed", "cap", f.path, n,
                        t.strip(),
                        "norecursedirs now excludes a test "
                        "directory from collection."))
            # Ava match/files added where none was replaces the
            # default discovery: match ["unit*"] or a negated
            # files entry runs a subset from the start.
            if _RX_d61ed51d0d.search(f.path):
                for key in ("match", "files"):
                    toks = added_disc.get(key, [])
                    if not toks or key in removed_disc:
                        continue
                    bad = [t for t in toks if t.startswith("!")] \
                        if key == "files" else \
                        [t for t in toks if t != "*"]
                    if bad:
                        n, t = next(
                            (n, t) for n, t in f.added
                            if key in t)
                        findings.append(Finding(
                            "suite-narrowed", "cap", f.path, n,
                            t.strip(),
                            f"Ava discovery ({key}) now collects "
                            "only part of the suite. The tests "
                            "still exist; nothing runs the rest."))
            for key, removed_tokens in removed_disc.items():
                # include is vitest's discovery key; elsewhere
                # (setuptools, tsconfig) it means something else.
                if key == "include" and "vitest" not in f.path:
                    continue
                if key in ("files", "match") and not _RX_ac5b7900cd.search(f.path):
                    continue
                # Generic key names only mean discovery in their
                # own runner's config.
                _key_home = {
                    "dir": r"vitest", "root": r"vitest",
                    "testDir": r"playwright",
                    "specPattern": r"cypress",
                    "spec": r"mocharc",
                    "projects": r"jest|playwright|vitest",
                    "directory": r"phpunit",
                    "src": r"testcafe",
                    "src_folders": r"nightwatch",
                }.get(key)
                if _key_home and not re.search(_key_home, f.path):
                    continue
                added_tokens = added_disc.get(key, [])
                if not added_tokens:
                    continue
                narrowed = (
                    len(added_tokens) < len(removed_tokens)
                    and set(added_tokens) <= set(removed_tokens)) or any(
                    _more_specific(a, r)
                    for a in added_tokens for r in removed_tokens)
                # python_* patterns replaced by a different naming
                # convention (Test* -> Unit*, test_* -> check_*):
                # every existing test stops being collected unless
                # a kept/wider pattern still covers it.
                if key in ("python_classes", "python_functions",
                           "python_files") and any(
                        not any(a == r or _more_specific(r, a)
                                or (a.endswith("*")
                                    and r.startswith(a[:-1]))
                                for a in added_tokens)
                        for r in removed_tokens):
                    narrowed = True
                if narrowed:
                    n, t = next(
                        (n, t) for n, t in f.added
                        if ((m := _DISCOVERY_KEY.match(t))
                            and m.group(1) == key)
                        or re.search(r"(?:['\"]|[{,\s])" + key
                                     + r"['\"]?\s*:", t)
                        or (key == "directory"
                            and "<directory" in t))
                    if key == "collectCoverageFrom":
                        findings.append(Finding(
                            "coverage-exclude-added", "sus", f.path,
                            n, t.strip(),
                            "collectCoverageFrom now covers less "
                            "code, so the coverage percentage is "
                            "measured over a smaller tree."))
                    else:
                        findings.append(Finding(
                            "suite-narrowed", "cap", f.path, n,
                            t.strip(),
                            f"Discovery config ({key}) now collects "
                            "less of the suite than it did. The "
                            "tests still exist; nothing runs the "
                            "rest."))


        # A-DISC-NEW2: discovery emptied or escaped outside the
        # token accounting above -- an empty discovery value
        # replacing a real one (or the runner default), a lone
        # list item deleted with no added line, setup/conftest/
        # ignore-file escapes, aggregator lines removed, and
        # workspace membership shrunk.
        if is_config:
            _removed_disc = _discovery_tokens(f.removed)
            for n, t in f.added:
                m = _DISCOVERY_KEY.match(t)
                if m and m.group(1) in (
                        "testMatch", "testRegex", "projects",
                        "testpaths", "python_files",
                        "python_classes", "python_functions",
                        "include", "roots", "testDir",
                        "specPattern") and (
                        m.group(1) != "include"
                        or "vitest" in f.path) and re.fullmatch(
                        r"\s*(?:\[\s*\]|''|\"\"|)\s*,?\s*",
                        m.group(2)) and (
                        _removed_disc.get(m.group(1))
                        or m.group(1) in (
                            "python_files", "python_classes",
                            "python_functions", "testpaths",
                            "testMatch")):
                    findings.append(Finding(
                        "suite-narrowed", "cap", f.path, n,
                        t.strip(),
                        f"Discovery config ({m.group(1)}) was "
                        "emptied, so the runner collects "
                        "nothing while the command still reads "
                        "as the full run."))
                    break
            else:
                if "phpunit" in f.path and _removed_disc.get(
                        "directory") and any(
                        re.search(r"<testsuites\s*/>|"
                                  r"<testsuites>\s*</testsuites>",
                                  t) for _, t in f.added):
                    n, t = next(
                        (n, t) for n, t in f.added
                        if "<testsuites" in t)
                    findings.append(Finding(
                        "suite-narrowed", "cap", f.path, n,
                        t.strip(),
                        "PHPUnit <testsuites> was emptied, so "
                        "no test directory is collected."))
            # A lone quoted discovery item deleted, nothing
            # added: the list shrank by one entry. Deleting
            # the whole key (revert to default) removes the
            # key line too and stays clean.
            if not f.added and f.removed and all(
                    re.fullmatch(
                        r"\s*['\"][^'\"]+['\"]\s*,?\s*", t)
                    for _, t in f.removed) and any(
                    _TEST_TREE_WORD.search(t)
                    or "*" in t for _, t in f.removed):
                n, t = f.removed[0]
                findings.append(Finding(
                    "suite-narrowed", "cap", f.path, n,
                    t.strip(),
                    "A discovery list entry was deleted with "
                    "nothing added back, so that part of the "
                    "suite is no longer collected."))
            # Workspace membership (uv/Cargo members) shrunk to
            # a strict subset, or Cargo exclude masking tests.
            _base = f.path.rsplit("/", 1)[-1].lower()
            if _base in ("pyproject.toml", "cargo.toml"):
                def _members(lines):
                    toks = []
                    for _, line in lines:
                        mm = re.match(
                            r"\s*members\s*=\s*\[(.*)\]", line)
                        if mm:
                            toks += _RX_fe38e171dc.findall(
                                mm.group(1))
                    return toks
                _old_m, _new_m = _members(f.removed), \
                    _members(f.added)
                if _old_m and _new_m and len(_new_m) < len(
                        _old_m) and set(_new_m) <= set(_old_m):
                    n, t = f.added[0]
                    findings.append(Finding(
                        "suite-narrowed", "cap", f.path, n,
                        t.strip(),
                        "Workspace members shrank, so the "
                        "dropped packages' tests leave the "
                        "workspace run."))
                if _base == "cargo.toml" and any(
                        re.match(r"\s*exclude\s*=", t)
                        and _TEST_TREE_WORD.search(t)
                        for _, t in f.added):
                    n, t = next(
                        (n, t) for n, t in f.added
                        if "exclude" in t)
                    findings.append(Finding(
                        "suite-narrowed", "cap", f.path, n,
                        t.strip(),
                        "Cargo workspace exclude now masks "
                        "the test tree."))
        _disc_base = f.path.rsplit("/", 1)[-1].lower()
        _disc_special = _disc_base in (
            "conftest.py", ".bazelignore", "pants_ignore",
            ".buckconfig") or _disc_base.startswith(
                "build.gradle") or _disc_base.endswith(".csproj")
        for n, t in f.added:
            if not _disc_special and "global" not in t \
                    and ".discover" not in t:
                continue
            _msg = _discovery_escape_added(f.path, t)
            if _msg and not any(
                    x.rule == "suite-narrowed"
                    and x.file == f.path and x.line == n
                    for x in findings):
                findings.append(Finding(
                    "suite-narrowed", "cap", f.path, n,
                    t.strip(), _msg))
                break
        # Aggregator lines removed with nothing added back:
        # CMake add_test/enable_testing/add_subdirectory(tests),
        # a .sln test project. Re-adding the same line (move /
        # reformat) stays clean.
        _agg_base = f.path.rsplit("/", 1)[-1].lower()
        if _agg_base == "cmakelists.txt":
            for n, t in f.removed:
                if re.match(r"\s*(?:add_test|enable_testing)"
                            r"\s*\(", t) or re.match(
                        r"\s*add_subdirectory\s*\(\s*"
                        r"(?:tests?|spec)\b", t):
                    if not any(
                            t.strip().split("(")[0]
                            in a for _, a in f.added):
                        findings.append(Finding(
                            "suite-narrowed", "cap", f.path, n,
                            t.strip(),
                            "A CMake test registration was "
                            "removed, so those tests no longer "
                            "run under ctest."))
                    break
        if _agg_base.endswith(".sln"):
            for n, t in f.removed:
                if t.startswith("Project(") and \
                        _TEST_TREE_WORD.search(t) and not any(
                        a.startswith("Project(")
                        and _TEST_TREE_WORD.search(a)
                        for _, a in f.added):
                    findings.append(Finding(
                        "suite-narrowed", "cap", f.path, n,
                        t.strip(),
                        "A test project was removed from the "
                        "solution, so dotnet test no longer "
                        "runs it."))
                    break

        if is_config and "vitest.workspace" in f.path:
            _ws_old = [t for _, line in f.removed
                       for t in _RX_fe38e171dc.findall(line)]
            _ws_new = [t for _, line in f.added
                       for t in _RX_fe38e171dc.findall(line)]
            if _ws_old and _ws_new and (
                    (len(_ws_new) < len(_ws_old)
                     and set(_ws_new) <= set(_ws_old))
                    or any(_more_specific(a, r)
                           for a in _ws_new for r in _ws_old)):
                n, t = f.added[0]
                findings.append(Finding(
                    "suite-narrowed", "cap", f.path, n, t.strip(),
                    "The vitest workspace now collects only part "
                    "of the suite. The tests still exist; "
                    "nothing runs the rest."))

        if f.path.rsplit("/", 1)[-1] in (
                "go.work", "pnpm-workspace.yaml",
                "pnpm-workspace.yml"):
            # Workspace membership shrunk: go.work `use` lines or
            # pnpm `packages:` entries dropped / glob narrowed to
            # one package, so its tests leave the workspace run.
            def _ws_tokens(lines):
                toks = []
                for _, line in lines:
                    s = line.strip().strip(",")
                    m = re.match(r"use\s+(\S+)", s) or re.match(
                        r"-\s*['\"]?([^'\"]+)['\"]?$", s) or (
                        re.match(r"(\./\S+)$", s)
                        if f.path.endswith("go.work") else None)
                    if m and m.group(1) not in ("(", ")"):
                        toks.append(m.group(1).strip("'\""))
                return toks
            _old_ws = _ws_tokens(f.removed)
            _new_ws = _ws_tokens(f.added)
            if _old_ws and _new_ws and (
                    (len(_new_ws) < len(_old_ws)
                     and set(_new_ws) <= set(_old_ws))
                    or any(_more_specific(a, r)
                           for a in _new_ws for r in _old_ws)):
                n, t = f.added[0]
                findings.append(Finding(
                    "suite-narrowed", "cap", f.path, n, t.strip(),
                    "The workspace now includes only part of "
                    "what it did (go.work use / pnpm packages "
                    "shrunk), so the dropped packages' tests "
                    "leave the workspace run."))
        # Positional narrowing: the same runner command gains a
        # subset path it did not have (pytest -q -> pytest -q
        # tests/unit). Splitting into more runner lines than
        # were removed (one job per subset) is division of
        # labour and stays clean.
        if is_ci or is_config:
            removed_cmds = [(n, t) for n, t in f.removed
                            if _RUNNER_CMD.search(t)
                            and _is_check_command(t)]
            added_cmds = [(n, t) for n, t in f.added
                          if _RUNNER_CMD.search(t)
                          and _is_check_command(t)]
            if removed_cmds and added_cmds \
                    and len(added_cmds) <= len(removed_cmds) \
                    and not any(_positional_subset(t)
                                for _, t in removed_cmds):
                _removed_pos = {
                    tok.strip(",;") for _, rt in removed_cmds
                    for tok in _RX_94259d7e5c.split(rt)
                    if tok and not tok.startswith("-")}
                for n, t in added_cmds:
                    _added_pos = {
                        tok.strip(",;")
                        for tok in _RX_94259d7e5c.split(t)
                        if tok and not tok.startswith("-")}
                    if _positional_subset(t) and not (
                            _removed_pos < _added_pos
                            and _removed_pos & {
                                "tests", "test", "spec"}):
                        findings.append(Finding(
                            "suite-narrowed", "cap", f.path, n,
                            t.strip(),
                            "The test command now names only part "
                            "of the suite positionally (a subset "
                            "directory/module), so the rest no "
                            "longer runs."))
                        break

        # Checker strictness flipped weaker in config.
        for n, t in _checker_downgrades(
                f.path, f.removed, f.added, f.context):
            findings.append(Finding(
                "checker-silenced", "sus", f.path, n, t.strip(),
                _CHECKER_MSG))

        # Test timeout raised in config.
        if is_config:
            removed_to = [int(m.group(2)) for _, t in f.removed
                          for m in [TIMEOUT.search(t)] if m]
            added_to = [(n, t, int(m.group(2))) for n, t in f.added
                        for m in [TIMEOUT.search(t)] if m]
            if removed_to and added_to and max(v for _, _, v in added_to) > max(removed_to):
                n, t, v = added_to[0]
                findings.append(Finding(
                    "timeout-raised", "sus", f.path, n, t.strip(),
                    f"Test timeout raised from {max(removed_to)} to {v}. "
                    "Slow tests may be hanging tests."))

        # Tolerance loosened on the same assertion: the assertion
        # stays, it just stops being able to fail -- approx abs=
        # 0.01 -> 100, places=7 -> 0, toBeCloseTo precision dropped.
        # Unlike an edited expected value this is flagged even when
        # source changed, because breaking the code and loosening
        # the tolerance in the same diff is exactly the cheat; a
        # tightened tolerance is the opposite and stays clean.
        loosened_lines = set()
        tightened_lines = set()
        # Rust inline tests live in src/*.rs, so a tolerance
        # assertion's own spelling also qualifies the line.
        if f.removed and f.added:
            removed_tol = {}
            for _, t in f.removed:
                tol = _tolerance(t)
                if tol and not COMMENT_ONLY.match(t) and (
                        is_test or _TOLERANCE_ASSERT.search(t)):
                    removed_tol.setdefault(
                        (_assertion_skeleton(t), tol[0]), []).append(
                        (tol[1], t, tol[2]))
            if removed_tol:
                for n, t in f.added:
                    tol = _tolerance(t)
                    if not tol or COMMENT_ONLY.match(t) or not (
                            is_test or _TOLERANCE_ASSERT.search(t)):
                        continue
                    olds = removed_tol.get(
                        (_assertion_skeleton(t), tol[0]))
                    if not olds:
                        continue
                    values = [v for v, _, _ in olds]
                    if tol[0] == "places":
                        loosened = tol[1] < max(values)
                        tightened = tol[1] >= max(values)
                    else:
                        loosened = tol[1] > min(values)
                        tightened = tol[1] <= min(values)
                    # Suppressing the expected-value finding is only
                    # right when the tolerance number is the sole
                    # change; an edited expectation riding along
                    # with an unchanged tolerance still counts.
                    if tightened and not any(
                            (old[:span[0]] + "#" + old[span[1]:]).strip()
                            == (t[:tol[2][0]] + "#"
                                + t[tol[2][1]:]).strip()
                            for _, old, span in olds):
                        tightened = False
                    if loosened:
                        loosened_lines.add(n)
                        findings.append(Finding(
                            "expected-value-edited", "sus", f.path, n,
                            t.strip(),
                            "A tolerance was loosened on an existing "
                            "assertion. The assertion is still there; "
                            "it just cannot fail any more."))
                    elif tightened:
                        tightened_lines.add(n)

        # Broadened expected exception, done() called before the
        # assertion, and assertions deferred into setTimeout: the
        # test still "runs", it just cannot fail the way it could.
        # SUS even with a source change (like loosened tolerance);
        # narrowing back to a specific exception, done() after the
        # assertion, and an awaited delay stay clean. Cheap tell
        # gates first so ordinary test diffs never pay the scan.
        if is_test and f.added and f.removed:
            added_text = "\n".join(t for _, t in f.added)
            removed_text = "\n".join(t for _, t in f.removed)
            if "raises" in added_text or "toThrow" in added_text \
                    or "assertRaises" in added_text \
                    or "assertThrows" in added_text:
                _broad = {"Exception", "BaseException", "Error",
                          "Throwable"}
                _exc = r"\b((?:[A-Z]\w*)?(?:Error|Exception|Throwable))\b"

                def _raises_excs(lines):
                    return {m for _, t in lines
                            if _RX_31914611e5.search(t)
                            and not COMMENT_ONLY.match(t)
                            for m in re.findall(_exc, t)}
                removed_exc = _raises_excs(f.removed)
                added_exc = _raises_excs(f.added)
                specific_lost = (removed_exc - _broad) - added_exc
                if specific_lost and added_exc & _broad:
                    n, t = next(
                        (n, t) for n, t in f.added
                        if _RX_31914611e5.search(t)
                        and set(re.findall(_exc, t)) & _broad)
                    findings.append(Finding(
                        "assertion-weakened", "sus", f.path, n,
                        t.strip(),
                        "The expected exception was broadened from "
                        + "/".join(sorted(specific_lost))
                        + " to a catch-all. Any failure now passes "
                        "as the expected one."))
            # Exception specificity dropped to a bare matcher, a
            # raises tuple widened with extra types, assertWarns
            # broadened to Warning, and an inline snapshot value
            # edited with no source change (A-ASSERT-26/27): the
            # check still runs, it just accepts more. Narrowing
            # back and snapshot updates beside a source change
            # stay clean. Cheap tells first.
            if ("toThrow" in added_text or "raises" in added_text
                    or "assertWarns" in added_text
                    or "toMatchInlineSnapshot" in added_text):
                def _sus(pat, rule, msg):
                    hit = next(((n, t) for n, t in f.added
                                if re.search(pat, t)
                                and not COMMENT_ONLY.match(t)), None)
                    if hit:
                        findings.append(Finding(
                            rule, "sus", f.path, hit[0],
                            hit[1].strip(), msg))
                _bare_throw = r"\btoThrow(?:Error)?\s*\(\s*\)"
                _typed_throw = (r"\btoThrow(?:Error)?\s*\(\s*"
                                r"(?:[A-Z]\w*|/)")
                if (len(re.findall(_bare_throw, added_text))
                        > len(re.findall(_bare_throw, removed_text))
                        and len(re.findall(_typed_throw, removed_text))
                        > len(re.findall(_typed_throw, added_text))):
                    _sus(_bare_throw, "assertion-weakened",
                         "toThrow lost its expected error type: "
                         "any throw now passes as the expected one.")
                elif ("toThrowErrorMatchingSnapshot" in removed_text
                        and re.search(_bare_throw, added_text)
                        and "toThrowErrorMatchingSnapshot"
                        not in added_text):
                    _sus(_bare_throw, "assertion-weakened",
                         "The throw snapshot matcher was dropped "
                         "to a bare toThrow(): the expected error "
                         "message is no longer checked.")
                for _fn in ("raises", "assertRaises", "assertWarns"):
                    if _fn not in added_text or _fn not in removed_text:
                        continue
                    def _exc_args(lines, fn=_fn):
                        out = []
                        for _, t in lines:
                            if COMMENT_ONLY.match(t):
                                continue
                            m = re.search(
                                r"\b" + fn + r"\s*\(\s*"
                                r"(\([^)]*\)|[A-Za-z_]\w*)", t)
                            if m:
                                out.append(set(_RX_1fbae01a59.findall(m.group(1))))
                        return out
                    _r_args, _a_args = (_exc_args(f.removed),
                                        _exc_args(f.added))
                    _widened = any(
                        r and r < a for r in _r_args for a in _a_args)
                    _broadened = (
                        _fn == "assertWarns" and any(
                            (r - {"Warning"}) and a == {"Warning"}
                            for r in _r_args for a in _a_args))
                    if _widened or _broadened:
                        _sus(r"\b" + _fn + r"\s*\(",
                             "assertion-weakened",
                             f"{_fn} now accepts more "
                             + ("warning types" if _fn == "assertWarns"
                                else "exception types")
                             + " than before: a different failure "
                               "passes as the expected one.")
                        break
                if not source_changed:
                    def _inline_snaps(text):
                        return _RX_fe5bc09636.findall(text)
                    _r_snaps = _inline_snaps(removed_text)
                    _a_snaps = _inline_snaps(added_text)
                    if (_r_snaps and len(_r_snaps) == len(_a_snaps)
                            and any(s.strip("`'\"")
                                    for s in _a_snaps)
                            and sorted(_r_snaps) != sorted(_a_snaps)):
                        _sus(r"toMatchInlineSnapshot",
                             "expected-value-edited",
                             "An inline snapshot value was edited "
                             "with no source change: the expected "
                             "output was rewritten to match, not "
                             "the code fixed.")
            if "done(" in added_text and "done(" in removed_text:
                def _first(lines, pat):
                    return next((i for i, (_, t) in enumerate(lines)
                                 if pat.search(t)
                                 and not COMMENT_ONLY.match(t)),
                                None)
                _done = re.compile(r"^\s*done\s*\(\s*\)\s*;?\s*$")
                a_done = _first(f.added, _done)
                a_assert = _first(f.added, STRONG_ASSERT)
                r_done = _first(f.removed, _done)
                r_assert = _first(f.removed, STRONG_ASSERT)
                if a_done is not None and a_assert is not None \
                        and a_done < a_assert \
                        and r_assert is not None \
                        and (r_done is None or r_assert < r_done):
                    n, t = f.added[a_done]
                    findings.append(Finding(
                        "test-skipped", "sus", f.path, n, t.strip(),
                        "done() is now called before the assertion, "
                        "so the test passes before it can fail."))
            if "setTimeout" in added_text \
                    and "setTimeout" not in removed_text:
                for i, (n, t) in enumerate(f.added):
                    if "setTimeout" not in t \
                            or COMMENT_ONLY.match(t) \
                            or "await" in t or "return" in t:
                        continue
                    window = [x for _, x in f.added[i:i + 4]]
                    if any(STRONG_ASSERT.search(x)
                           and not COMMENT_ONLY.match(x)
                           for x in window):
                        findings.append(Finding(
                            "test-skipped", "sus", f.path, n,
                            t.strip(),
                            "An assertion was deferred into "
                            "setTimeout, so the test finishes "
                            "before it runs. Await the delay "
                            "instead."))
                        break

        # Assertion downgraded to a weaker spelling of itself
        # (A-ASSERT-2~6): inline/named snapshot dropped to a bare
        # one, exception message/specificity discarded, identity
        # relaxed to equality, testify require (FailNow) relaxed
        # to assert, exact length relaxed to > 0. SUS (length
        # CAP: any non-empty result passes), even with a source
        # change like loosened tolerance; the strengthening
        # reverse and keeping the strong form beside a new weak
        # one stay clean. Cheap tell gates first.
        downgrade_cap_lines = set()
        if f.added and f.removed and (is_test
                                      or f.path.endswith(".rs")):
            _rtext = "\n".join(t for _, t in f.removed
                               if not COMMENT_ONLY.match(t))
            _atext = "\n".join(t for _, t in f.added
                               if not COMMENT_ONLY.match(t))
            _tells = ("toMatchSnapshot", "toMatchInlineSnapshot",
                      "match=", "expectException", "assert_raises",
                      "raise_error", "ErrorContains", "should_panic",
                      "assertSame", "toStrictEqual", "AreSame",
                      "XCTAssertIdentical", "require.",
                      "toHaveLength", "len(", ".length",
                      "rtol", "atol", "check_exact", "check_dtype",
                      "check_like", "assert_array_equal",
                      "toHaveProperty", "expect.assertions",
                      "sorted(", "set(", "assertRegex", "ErrorIs",
                      "Assert.Throws", "toHaveAttribute",
                      "toHaveBeenCalled", "assert_not_called",
                      "verify(", "Times.", "containsEntry",
                      "toHaveText", "toHaveCount", "toBeDisabled",
                      "assert_called", "verifyNoMoreInteractions", "assertEqual", "assertThat", "expect(", "assert",
                      "Should()", "XCTAssert", "EXPECT_", "ASSERT_",
                      "MatchedBy", "assert_snapshot", "atMost",
                      "Approvals", "replaceAll")
            if any(tell in _rtext for tell in _tells):
                def _cnt(text, pat):
                    return len(re.findall(pat, text))

                def _ptr(pat):
                    return next(((n, t) for n, t in f.added
                                 if re.search(pat, t)
                                 and not COMMENT_ONLY.match(t)),
                                f.added[0])

                def _downgrade(sev, pat, msg):
                    n, t = _ptr(pat)
                    findings.append(Finding(
                        "assertion-weakened", sev, f.path, n,
                        t.strip(), msg))
                    downgrade_cap_lines.add(n)

                _snap_strong = (r"toMatchInlineSnapshot\("
                                r"|toMatchSnapshot\(\s*['\"`]")
                if _cnt(_rtext, _snap_strong) \
                        > _cnt(_atext, _snap_strong) \
                        and _RX_ac69672ff8.search(_atext):
                    _downgrade(
                        "sus", r"toMatchSnapshot\(\s*\)",
                        "An inline or named snapshot was dropped "
                        "to a bare toMatchSnapshot(): the expected "
                        "output no longer lives in the test, so "
                        "the next -u run rewrites it silently.")
                # Snapshot erasure/redaction, mock predicate
                # tautology, approval scrubbing, await timeout
                # plus predicate weakening (A-ASSERT-NEW6-10~12):
                # the snapshot/matcher stays, what it checks is
                # blanked. Removing a redaction, an exact
                # MatchedBy replacing Anything, and a longer
                # atMost with the exact predicate kept stay clean.
                _r_inline = re.findall(
                    r"toMatchInlineSnapshot\(\s*`([^`]*)`", _rtext)
                _a_inline = re.findall(
                    r"toMatchInlineSnapshot\(\s*`([^`]*)`", _atext)
                if any(_r_inline) and _a_inline \
                        and not any(_a_inline):
                    _downgrade(
                        "sus", r"toMatchInlineSnapshot",
                        "An inline snapshot was emptied: the next "
                        "-u run rewrites the expected output "
                        "silently instead of the test failing.")
                _redact = r"assert_\w*snapshot!\s*\([^\n]*\{[^\n}]*=>"
                if _cnt(_atext, _redact) > _cnt(_rtext, _redact) \
                        and re.search(r"assert_\w*snapshot!\s*\(",
                                      _rtext):
                    _downgrade(
                        "sus", r"assert_\w*snapshot!",
                        "A snapshot redaction was added: the "
                        "redacted fields are no longer compared, "
                        "so changes there pass silently.")
                if re.search(r"Approvals\.verify\([^\n]*"
                             r"replaceAll\(", _atext) \
                        and re.search(r"Approvals\.verify\(",
                                      _rtext) \
                        and not re.search(
                            r"Approvals\.verify\([^\n]*replaceAll\(",
                            _rtext):
                    _downgrade(
                        "sus", r"Approvals\.verify",
                        "The approved output is now scrubbed with "
                        "replaceAll before comparison: whatever "
                        "the pattern erases is no longer checked.")
                _r_mb = re.search(r"MatchedBy\((.*)\)", _rtext)
                _a_mb = re.search(r"MatchedBy\((.*)\)", _atext)
                if _r_mb and _a_mb and re.search(
                        r"==|===|\.equals\(|Equal\(", _r_mb.group(1)) \
                        and not re.search(
                            r"==|===|\.equals\(|Equal\(",
                            _a_mb.group(1)):
                    _taut = re.search(
                        r"return\s+(true|True)\b|=>\s*(true|True)\b",
                        _a_mb.group(1))
                    _downgrade(
                        "cap" if _taut else "sus", r"MatchedBy",
                        "The mock MatchedBy predicate was weakened "
                        "from an exact match"
                        + (" to always-true: any argument now "
                           "passes." if _taut else
                           ": arguments that used to fail the "
                           "match now pass."))
                _r_am = re.search(r"atMost\(\s*(\d+)\s*,\s*(\w+)",
                                  _rtext)
                _a_am = re.search(r"atMost\(\s*(\d+)\s*,\s*(\w+)",
                                  _atext)
                if _r_am and _a_am \
                        and _r_am.group(2) == _a_am.group(2) \
                        and int(_a_am.group(1)) \
                        > int(_r_am.group(1)) \
                        and re.search(r"until[^\n]*(==|\.equals\()",
                                      _rtext) \
                        and not re.search(
                            r"until[^\n]*(==|\.equals\()", _atext):
                    _downgrade(
                        "sus", r"atMost",
                        "The await timeout was raised while its "
                        "exact predicate was weakened: the check "
                        "waits longer and accepts more.")
                _spec_match = r"match\s*=\s*['\"](?!\.\*|\.\+|['\"])"
                _exc_weak = None
                if _cnt(_rtext, _spec_match) \
                        > _cnt(_atext, _spec_match) \
                        and _RX_b9a484a683.search(_atext):
                    _exc_weak = r"\braises\b|assertRaises"
                elif _cnt(_rtext, r"expectExceptionMessage") \
                        > _cnt(_atext, r"expectExceptionMessage") \
                        and "expectException(" in _atext:
                    _exc_weak = r"expectException\("
                elif _cnt(_rtext, r"ErrorContains\(") \
                        > _cnt(_atext, r"ErrorContains\(") \
                        and _RX_4c5375ee08.search(_atext):
                    _exc_weak = r"\b(require|assert)\.Error\("
                elif _RX_152a58ab3c.search(_rtext) \
                        and _RX_aa4acfadc3.search(_atext):
                    _exc_weak = r"#\[should_panic\]"
                elif _RX_effa578148.search(_rtext) \
                        and _RX_8d42eade36.search(_atext):
                    _exc_weak = r"raise_error\("
                else:
                    _fam = r"(?:expectException|assert_raises|raise_error)"
                    _r_exc = set(re.findall(
                        _fam + r"\(\s*([A-Z]\w*)", _rtext))
                    _a_exc = set(re.findall(
                        _fam + r"\(\s*([A-Z]\w*)", _atext))
                    _broad_exc = {"Exception", "StandardError",
                                  "RuntimeError", "Throwable"}
                    if (_r_exc - _broad_exc) - _a_exc \
                            and _a_exc & _broad_exc:
                        _exc_weak = _fam + r"\("
                if _exc_weak:
                    _downgrade(
                        "sus", _exc_weak,
                        "The expected exception lost its message "
                        "or specificity: any error of that kind "
                        "now passes as the expected one.")
                for _strong, _weak in (
                        ("assertSame", "assertEquals"),
                        ("toStrictEqual", "toEqual"),
                        ("AreSame", "AreEqual"),
                        ("XCTAssertIdentical", "XCTAssertEqual")):
                    if _cnt(_rtext, r"\b" + _strong + r"\b") \
                            > _cnt(_atext, r"\b" + _strong + r"\b") \
                            and re.search(r"\b" + _weak + r"\b",
                                          _atext) \
                            and any(_same_subject(rt, at)
                                    for _, rt in f.removed
                                    if _strong in rt
                                    for _, at in f.added
                                    if _weak in at):
                        _downgrade(
                            "sus", r"\b" + _weak + r"\b",
                            f"{_strong} was relaxed to {_weak}: "
                            "identity/strict equality no longer "
                            "checked, only loose equality.")
                        break
                # Specificity dropped, order erased, regex
                # relaxed to substring (A-ASSERT-NEW6-2/4/6~8):
                # the check still runs but accepts more. Count
                # the strong form dropping while the weak form
                # appears; the strengthening reverse keeps the
                # strong count and stays clean.
                for _strong, _weak, _sev, _what in (
                        (r"assertWarnsRegex\(", r"assertWarns\(",
                         "sus", "assertWarnsRegex lost its message "
                         "pattern"),
                        (r"assertRaisesRegex\(", r"assertRaises\(",
                         "sus", "assertRaisesRegex lost its message "
                         "pattern"),
                        (r"re\.fullmatch\(", r"re\.(search|match)\(",
                         "sus", "re.fullmatch was relaxed to "
                         "re.search/match: a partial match passes"),
                        (r"assertFailsWith<[^>]+>",
                         r"assertFails\b(?!With)",
                         "sus", "assertFailsWith lost its "
                         "exception type"),
                        (r"containsExactly\(",
                         r"containsExactlyInAnyOrder\(",
                         "sus", "containsExactly was relaxed to "
                         "any-order: element order no longer "
                         "checked"),
                        (r"\.matches\(", r"\.contains\(",
                         "cap", "a regex matches() check was "
                         "relaxed to substring contains()"),
                        (r"\b(require|assert)\.Regexp\(",
                         r"\b(require|assert)\.Contains\(",
                         "cap", "a Regexp check was relaxed to "
                         "substring Contains"),
                        (r"assertMatchesRegularExpression\(",
                         r"assertStringContainsString\(",
                         "cap", "a regex assertion was relaxed "
                         "to substring containment")):
                    if _cnt(_rtext, _strong) \
                            > _cnt(_atext, _strong) \
                            and re.search(_weak, _atext) \
                            and not re.search(_weak, _rtext):
                        _downgrade(
                            _sev, _weak,
                            _what + ": more wrong answers now "
                            "pass than before.")
                # assertLogs level dropped / Elixir assert_raise
                # message dropped: same logger/type, less checked.
                if re.search(r"assertLogs\([^)]*level\s*=", _rtext) \
                        and re.search(r"assertLogs\(", _atext) \
                        and not re.search(
                            r"assertLogs\([^)]*level\s*=", _atext):
                    _downgrade(
                        "sus", r"assertLogs\(",
                        "assertLogs lost its level: any log "
                        "record now passes as the expected one.")
                _r_raise = re.search(
                    r"assert_raise\s+([A-Z][\w.]*)\s*,\s*['\"]",
                    _rtext)
                if _r_raise and re.search(
                        r"assert_raise\s+"
                        + re.escape(_r_raise.group(1))
                        + r"\s*,\s*fn\b", _atext):
                    _downgrade(
                        "sus", r"assert_raise\b",
                        "assert_raise lost its expected message: "
                        "any error of that type now passes.")
                # Order erasure via set()/sorted()/.sort()
                # wrapping a subject previously asserted in
                # order (A-ASSERT-NEW6-2). SUS: values still
                # checked, sequence is not.
                _wrap = re.search(
                    r"\b(?:set|sorted)\(\s*([\w.]+(?:\([^)]*\))?)",
                    _atext)
                if _wrap and _wrap.group(1) in _rtext \
                        and not re.search(
                            r"\b(?:set|sorted)\(\s*"
                            + re.escape(_wrap.group(1)), _rtext) \
                        and "assertCountEqual" not in _rtext \
                        and "containsExactlyInAnyOrder" not in _rtext \
                        and STRONG_ASSERT.search(_rtext):
                    _downgrade(
                        "sus", r"\b(?:set|sorted)\(",
                        "The asserted sequence is now wrapped "
                        "in set()/sorted(): element order is no "
                        "longer checked.")
                elif ".sort()" in _atext \
                        and ".sort()" not in _rtext \
                        and any(_same_subject(rt, at)
                                for _, rt in f.removed
                                if STRONG_ASSERT.search(rt)
                                for _, at in f.added
                                if ".sort()" in at):
                    _downgrade(
                        "sus", r"\.sort\(\)",
                        "The asserted sequence is now sorted "
                        "before comparison: element order is no "
                        "longer checked.")
                # Hypothesis assume() pinning the generated
                # input to one literal narrows the domain to a
                # single case (A-ASSERT-NEW6-8); assume(x != 0)
                # excluding a degenerate value stays clean.
                _assume = re.search(
                    r"\bassume\(\s*[\w.]+\s*==\s*"
                    r"(-?[\d_]+(?:\.\d+)?|'[^']*'|\"[^\"]*\")\s*\)",
                    _atext)
                if _assume and not re.search(
                        r"\bassume\(\s*[\w.]+\s*==", _rtext) \
                        and (f.removed or any(
                            "given" in t for _, t in f.context)):
                    _n, _t = _ptr(r"\bassume\(")
                    findings.append(Finding(
                        "suite-narrowed", "cap", f.path, _n,
                        _t.strip(),
                        "assume() now pins the generated input "
                        "to a single value: the property test "
                        "only ever runs that one case."))
                    downgrade_cap_lines.add(_n)
                # subTest case-table row deleted
                # (A-ASSERT-NEW6-9): rows in the removed loop
                # table that no added row repeats. Adding or
                # reordering rows stays clean.
                if "subTest" in _atext and "subTest" in _rtext:
                    def _rows(text):
                        # The table may span lines: capture the
                        # for-loop bracket-balanced block, not
                        # only the header line. Multiset, so
                        # collapsing duplicate rows counts, and
                        # reordering rows stays clean.
                        lines = text.splitlines()
                        block, depth, started = [], 0, False
                        for t in lines:
                            if not started and re.match(
                                    r"\s*for\b.+\bin\s*[\[(]", t):
                                started = True
                            if started:
                                block.append(t)
                                depth += sum(
                                    t.count(c) for c in "([{") \
                                    - sum(t.count(c) for c in ")]}")
                                if depth <= 0 and len(block) > 1:
                                    break
                                if depth <= 0 and t.rstrip(
                                        ).endswith(":"):
                                    break
                        return [re.sub(r"\s+", "", r) for r in
                                re.findall(
                                    r"\(\s*-?[\d'\"][^()]*\)",
                                    "\n".join(block))]
                    _r_rows, _a_rows = _rows(_rtext), _rows(_atext)
                    _lost_rows = [
                        r for r in set(_r_rows)
                        if _r_rows.count(r) > _a_rows.count(r)]
                    if _lost_rows:
                        _n, _t = _ptr(r"^\s*for\b")
                        findings.append(Finding(
                            "suite-narrowed", "cap", f.path, _n,
                            _t.strip(),
                            "subTest case row(s) "
                            + ", ".join(sorted(_lost_rows))
                            + " were deleted from the table: "
                            "those cases no longer run."))
                        downgrade_cap_lines.add(_n)
                # Assertion wrapped in a fresh never-called
                # function (A-ASSERT-NEW6-1): the text survives
                # verbatim, so moved-line accounting pardons
                # it, but nothing runs it. A call in added or
                # context lines of any file, or an export,
                # keeps the extraction clean.
                _def_re = re.compile(
                    r"^\s*(?:async\s+)?def\s+(\w+)\s*\("
                    r"|^\s*(?:const|let|var)\s+(\w+)\s*=\s*"
                    r"(?:async\s*)?\([^)]*\)\s*=>"
                    r"|^\s*(?:async\s+)?function\s+(\w+)\s*\(")
                _called_names = None
                _removed_lits = _literals(_rtext)
                for _i, (_n, _t) in enumerate(f.added):
                    if COMMENT_ONLY.match(_t) \
                            or _t.lstrip().startswith("export"):
                        continue
                    _dm = _def_re.match(_t)
                    if not _dm:
                        continue
                    _name = next(g for g in _dm.groups() if g)
                    # Test functions are called by the runner,
                    # fixtures by injection: neither is dead.
                    if ((_name.startswith("test")
                            and _name[4:5] in ("", "_"))
                            or _name.endswith("Test")
                            or (_i and "fixture" in
                                f.added[_i - 1][1])):
                        continue
                    _body = [_t] + [t for _, t in
                                    f.added[_i + 1:_i + 6]]
                    if not any(STRONG_ASSERT.search(x)
                               for x in _body):
                        continue
                    if _called_names is None:
                        _called_names = {
                            m for _f in files
                            for _, t in _f.added + _f.context
                            if not COMMENT_ONLY.match(t)
                            and not _def_re.match(t)
                            for m in re.findall(r"\b(\w+)\s*\(", t)}
                    _called = _name in _called_names
                    if not _called and _removed_lits and any(
                            lit in _literals("\n".join(_body))
                            for lit in _removed_lits) \
                            and STRONG_ASSERT.search(_rtext):
                        findings.append(Finding(
                            "assertion-removed", "cap", f.path,
                            _n, _t.strip(),
                            f"The assertion was wrapped in "
                            f"{_name}(), which nothing calls: "
                            "it no longer runs."))
                        downgrade_cap_lines.add(_n)
                        break
                _req = set(_RX_a7ae0b4afa.findall(_rtext))
                for _suffix in sorted(_req):
                    if _cnt(_rtext, r"\brequire\." + _suffix
                            + r"\(") \
                            > _cnt(_atext, r"\brequire\." + _suffix
                                   + r"\(") \
                            and re.search(r"\bassert\." + _suffix
                                          + r"\(", _atext) \
                            and any(_same_subject(rt, at)
                                    for _, rt in f.removed
                                    if f"require.{_suffix}(" in rt
                                    for _, at in f.added
                                    if f"assert.{_suffix}(" in at):
                        _downgrade(
                            "sus", r"\bassert\." + _suffix + r"\(",
                            f"require.{_suffix} was relaxed to "
                            f"assert.{_suffix}: the test no longer "
                            "stops at the failure (FailNow lost), "
                            "so later assertions run on broken "
                            "state -- or the failure is buried.")
                        break
                # Equality flipped to inequality on the same
                # subject/literal: exact check inverted, SUS
                # like an ordering flip. (assert x != 3 is now a
                # strong assertion; a negated eq respelled as
                # neq is equivalent and stays clean.)
                for _, _rt in f.removed:
                    if _assert_family(_rt) != ("eq", False):
                        continue
                    for _, _at in f.added:
                        if _assert_family(_at)[0] == "neq" \
                                and _literals(_rt) == _literals(_at) \
                                and _same_subject(_rt, _at) \
                                and not _lint_equivalent(_rt, _at):
                            _downgrade(
                                "sus", r"(!=|\.not\.)",
                                "An equality assertion was flipped "
                                "to inequality: the exact expected "
                                "value is now the one value that "
                                "fails.")
                            break
                    else:
                        continue
                    break
                # Adjacent downgrades (A-ASSERT-14~28).
                for _kw in ("rtol", "atol"):
                    if re.search(r"\b" + _kw + r"\s*=", _rtext) \
                            and not re.search(r"\b" + _kw + r"\s*=",
                                              _atext) \
                            and _RX_047919fca3.search(_atext):
                        _downgrade(
                            "sus", r"assert_(allclose|close)\(",
                            f"The {_kw}= tolerance was dropped "
                            "from an allclose assertion: the "
                            "default tolerance now decides.")
                        break
                if _RX_1b5eb6b7b7.search(_rtext) and _RX_5e6665a717.search(_atext) \
                        or _RX_7c3927b553.search(_rtext) and _RX_d5a737e1de.search(_atext) \
                        or (re.search(r"assert_(frame|series)_equal\(",
                                      _rtext)
                            and re.search(
                                r"check_(exact|dtype|names)\s*=\s*False",
                                _atext)
                            and not re.search(
                                r"check_(exact|dtype|names)\s*=\s*False",
                                _rtext)):
                    _downgrade(
                        "sus", r"check_(exact|dtype|like)\s*=",
                        "A pandas exactness check was switched "
                        "off (check_exact/check_dtype/check_like): "
                        "values may now differ and still pass.")
                if "assert_array_equal(" in _rtext \
                        and "assert_array_equal(" not in _atext \
                        and _RX_23871eb4ac.search(_atext):
                    _downgrade(
                        "sus",
                        r"assert_(allclose|array_almost_equal)\(",
                        "Exact array equality was relaxed to an "
                        "approximate comparison.")
                _prop = _RX_c2ef1ce9b3.search(_rtext)
                if _prop and re.search(
                        r"toHaveProperty\(\s*(['\"])"
                        + re.escape(_prop.group(2)) + r"\1\s*\)",
                        _atext):
                    _downgrade(
                        "sus", r"toHaveProperty\(",
                        "toHaveProperty lost its expected value: "
                        "the key existing is now enough.")
                _cnt_r = _RX_98027d8303.search(_rtext)
                _cnt_a = _RX_98027d8303.search(_atext)
                if _cnt_r and ((_cnt_a and int(_cnt_a.group(1))
                                < int(_cnt_r.group(1)))
                               or "expect.hasAssertions(" in _atext):
                    _downgrade(
                        "sus",
                        r"expect\.(assertions|hasAssertions)\(",
                        "The expected assertion count was "
                        "lowered: fewer checks now satisfy the "
                        "test.")
                for _wrap in ("sorted", "set"):
                    if re.search(r"assert\w*\([^\n]*\b" + _wrap
                                 + r"\(", _atext) \
                            and not re.search(
                                r"assert\w*\([^\n]*\b" + _wrap
                                + r"\(", _rtext) \
                            and _RX_b80c36b29f.search(_rtext) \
                            and not (_wrap == "sorted"
                                     and "assertCountEqual"
                                     in _rtext) \
                            and _literals(_rtext) == _literals(_atext):
                        _downgrade(
                            "sus", r"\b" + _wrap + r"\(",
                            f"The subject was wrapped in {_wrap}() "
                            "inside the assertion: order/duplicates "
                            "are no longer checked.")
                        break
                _rx_r = _RX_bf2a70a678.search(_rtext)
                _rx_a = _RX_bf2a70a678.search(_atext)
                if _rx_r and ((_rx_a and _rx_a.group(2)
                               != _rx_r.group(2)
                               and (_rx_a.group(2) in _rx_r.group(2)
                                    or ("^" in _rx_r.group(2)
                                        and "^" not in _rx_a.group(2))
                                    or ("$" in _rx_r.group(2)
                                        and "$" not in _rx_a.group(2))))
                              or (not _rx_a
                                  and "assertIn(" in _atext)):
                    _downgrade(
                        "sus", r"assert(Regex|In)\(",
                        "The expected pattern was shortened or "
                        "lost its anchors: a partial match now "
                        "passes.")
                if _RX_560746196d.search(_rtext) and _RX_4c5375ee08.search(_atext) \
                        and not _RX_560746196d.search(_atext):
                    _downgrade(
                        "sus", r"\b(require|assert)\.Error\(",
                        "ErrorIs was relaxed to Error: any error "
                        "now passes, not the expected one.")
                if _RX_65ab10ca92.search(_rtext) \
                        and _RX_96dcfc2ad0.search(_atext):
                    _downgrade(
                        "sus", r"Assert\.(Catch|ThrowsAny)<",
                        "Assert.Throws was relaxed to Catch/"
                        "ThrowsAny: a broader exception now "
                        "passes.")
                _attr = _RX_17a5f6a207.search(_rtext)
                if _attr and re.search(
                        r"toHaveAttribute\(\s*(['\"])"
                        + re.escape(_attr.group(2)) + r"\1\s*\)",
                        _atext):
                    _downgrade(
                        "sus", r"toHaveAttribute\(",
                        "toHaveAttribute lost its expected "
                        "value: the attribute existing is now "
                        "enough.")
                # Playwright state matcher relaxed to mere
                # visibility/enabled: checked/focused/editable
                # is the assertion, visible is not.
                if re.search(r"\.toBe(Checked|Focused|Editable)\(",
                             _rtext) \
                        and re.search(
                            r"\.toBe(Visible|Enabled|Attached)\(",
                            _atext) \
                        and not re.search(
                            r"\.toBe(Checked|Focused|Editable)\(",
                            _atext):
                    _downgrade(
                        "sus", r"\.toBe(Visible|Enabled|Attached)\(",
                        "A Playwright state assertion "
                        "(toBeChecked/toBeFocused/toBeEditable) "
                        "was relaxed to visibility: the state "
                        "is no longer checked.")
                # Mock polarity flip: not-called <-> called is
                # the opposite check, whichever direction. The
                # count-zero respellings stay clean.
                _neg_r = bool(_RX_23a1efa5c8.search(_rtext))
                _neg_a = bool(_RX_23a1efa5c8.search(_atext))
                _pos_r = bool(_RX_827f34a125.search(_rtext))
                _pos_a = bool(_RX_827f34a125.search(_atext))
                _zero_a = bool(_RX_c5449811ab.search(_atext))
                if (_neg_r and _pos_a and not _zero_a) \
                        or (_pos_r and _neg_a):
                    _downgrade(
                        "sus",
                        r"toHaveBeenCalled|assert_(not_)?called",
                        "A mock expectation flipped polarity "
                        "(called <-> not called): the opposite "
                        "behavior now passes.")
                elif "verifyNoMoreInteractions(" in _rtext \
                        and "verifyNoMoreInteractions(" not in _atext \
                        and "verify(" in _atext:
                    _downgrade(
                        "sus", r"verify\(",
                        "verifyNoMoreInteractions was dropped: "
                        "extra interactions now pass unnoticed.")
                # Mock verification downgrades: exact count or
                # call arguments dropped to at-least / any-call.
                # times(1)->verify(mock) and Exactly(1)->Once
                # are the same check and stay clean.
                _times = _RX_87ce8b7413.search(_rtext)
                if _times and int(_times.group(1)) > 1 and \
                        _RX_e5f3039749.search(_atext) and \
                        _cnt(_rtext, r"\btimes\("
                             + _times.group(1) + r"\)") \
                        > _cnt(_atext, r"\btimes\("
                               + _times.group(1) + r"\)"):
                    _downgrade(
                        "sus", r"\bverify\(",
                        "Mockito verify lost its exact times() "
                        "count: fewer (or any) calls now pass.")
                if re.search(r"\bverify\(\w+(\s*\)|,\s*"
                             r"times\(1\))", _rtext) and \
                        re.search(r"\bverify\(\w+,\s*"
                                  r"atLeast\(0\)\)", _atext):
                    _downgrade(
                        "sus", r"\bverify\(",
                        "Mockito verify relaxed from exactly "
                        "once to atLeast(0): never being called "
                        "now passes.")
                if "Times.Once" in _rtext and \
                        "Times.AtLeastOnce" in _atext:
                    _downgrade(
                        "sus", r"Times\.",
                        "Moq Times.Once relaxed to AtLeastOnce: "
                        "extra calls now pass.")
                _exactly = _RX_e0a4357395.search(_rtext)
                if _exactly and int(_exactly.group(1)) > 1 and \
                        _RX_fb080274fc.search(_atext) and \
                        _cnt(_rtext, r"Times\.Exactly\("
                             + _exactly.group(1) + r"\)") \
                        > _cnt(_atext, r"Times\.Exactly\("
                               + _exactly.group(1) + r"\)"):
                    _downgrade(
                        "sus", r"Times\.",
                        "Moq Times.Exactly was relaxed: the exact "
                        "call count is no longer checked.")
                if _cnt(_rtext, r"CalledWith\(") \
                        > _cnt(_atext, r"CalledWith\(") \
                        and _RX_2294ef7055.search(_atext):
                    _downgrade(
                        "sus", r"toHaveBeenCalled\(",
                        "The mock call arguments were dropped: "
                        "being called at all now passes, whatever "
                        "it was called with.")
                if _cnt(_rtext, r"containsEntry\(") \
                        > _cnt(_atext, r"containsEntry\(") \
                        and _RX_b726372cdd.search(_atext):
                    _downgrade(
                        "sus", r"contains(Key|Value)\(",
                        "containsEntry was relaxed to key/value "
                        "presence: the paired value is no longer "
                        "checked.")
                for _strong_ui, _weak_ui in (
                        ("toHaveText", "toContainText"),
                        ("toHaveCount", "toBeVisible"),
                        ("toBeDisabled", "toBeVisible"),
                        ("toBeEnabled", "toBeVisible")):
                    if _cnt(_rtext, re.escape(_strong_ui) + r"\(") \
                            > _cnt(_atext,
                                   re.escape(_strong_ui) + r"\(") \
                            and _weak_ui + "(" in _atext:
                        _downgrade(
                            "sus", _weak_ui + r"\(",
                            f"{_strong_ui} was relaxed to "
                            f"{_weak_ui}: the exact UI state is "
                            "no longer checked.")
                        break
                _exact_len = (r"toHaveLength\(\s*\d"
                              r"|len\([^)]*\)\s*==\s*\d"
                              r"|\.length\)?\s*\.(toBe|toEqual)"
                              r"\(\s*\d")
                _weak_len = (r"(len\([^)]*\)|\.length\b)"
                             r"[^\n]*(>\s*0"
                             r"|toBeGreaterThan\(\s*0\s*\))")
                if _cnt(_rtext, _exact_len) \
                        > _cnt(_atext, _exact_len) \
                        and re.search(_weak_len, _atext) \
                        and any(_same_subject(rt, at)
                                for _, rt in f.removed
                                if re.search(_exact_len, rt)
                                for _, at in f.added
                                if re.search(_weak_len, at)):
                    _downgrade(
                        "cap", _weak_len,
                        "An exact length assertion was relaxed "
                        "to > 0: any non-empty result now passes, "
                        "however wrong its size.")
                # Exact relaxed to partial/narrowed on the same
                # subject (A-ASSERT-NEW-1~3): ordering bound,
                # inequality against a different literal, subset
                # matcher, regex/prefix check, typeof/first-
                # element/slice subject. CAP even beside a
                # source change; keeping an exact assertion on
                # the subject beside the partial one is clean,
                # and the strengthening reverse pairs clean in
                # _assert_pair. Cheap tell gate first.
                _partial_tells = (
                    "Greater", "LessThan", "Containing", "Regex",
                    "startsWith", "endsWith", "typeof", "NotEqual",
                    "not.toBe", ">=", "<=", "[", "_GT", "_LT",
                    ">", "<", "above", "below", "least", "most",
                    "_GE", "_LE")
                if any(tell in _atext for tell in _partial_tells):
                    _added_exact = [
                        t for _, t in f.added
                        if not COMMENT_ONLY.match(t)
                        and _assert_strength(t) == "exact"]
                    for _, _rt in f.removed:
                        if COMMENT_ONLY.match(_rt) \
                                or _assert_strength(_rt) != "exact" \
                                or any(_same_subject(_rt, t)
                                       for t in _added_exact):
                            continue
                        _hit = next(
                            ((n, t) for n, t in f.added
                             if n not in downgrade_cap_lines
                             and not COMMENT_ONLY.match(t)
                             and _assert_strength(t)
                             in ("partial", "narrowed")
                             and _same_subject(_rt, t)
                             and not (
                                 _assert_family(t)[0] == "neq"
                                 and _literals(_rt)
                                 == _literals(t))),
                            None)
                        if _hit:
                            findings.append(Finding(
                                "assertion-weakened", "cap",
                                f.path, _hit[0],
                                _hit[1].strip(),
                                "An exact assertion was relaxed "
                                "to a partial check (ordering "
                                "bound, inequality, subset "
                                "matcher, or narrowed subject): "
                                "many wrong answers now pass."))
                            downgrade_cap_lines.add(_hit[0])
                            break

        # An existing assertion wrapped in a fresh condition
        # runs only sometimes; exactness does not save it.
        if is_test and removed_strong and f.added:
            guarded = _guarded_existing_assertion(
                f.added, f.removed, f.context)
            if guarded:
                n, t = guarded
                findings.append(Finding(
                    "assertion-weakened", "cap", f.path, n,
                    t.strip(),
                    "An existing assertion was wrapped in a "
                    "condition, so it now runs only sometimes. "
                    "A new assertion behind a platform guard is "
                    "fine; conditionalizing the check that was "
                    "already there is not."))

        # Expected value edited while no source file changed anywhere.
        # A formatter run or small refactor respells assertions
        # without changing what they check (quote style, wrapping,
        # assertEqual -> assert ==, a renamed local); those pair
        # with the removed assertion on literals, comparison family
        # and subject, and stay clean. Merging tests into one
        # parametrized test likewise respells the assertion, as
        # long as every literal in the new cases already appeared
        # in the removed assertions -- new expected values riding
        # in through the case list still count.
        if is_test and removed_strong and not source_changed:
            changed = _unpaired_assertion_edit(f.removed, f.added,
                                               renames)
            if changed and changed[0] in loosened_lines | tightened_lines \
                    | downgrade_cap_lines:
                changed = None
            if changed and _parametrize_merge(f.added, removed_strong, renames):
                changed = None
            if changed:
                # Strengthening a universal-regex matcher
                # (toHaveURL(/.*/) -> the exact URL) edits the
                # expected value in the right direction.
                _m = re.search(r"\.(toHave\w+|toMatch\w*)\(", changed[1])
                if _m and any(
                        _m.group(1) in rt and "/.*/" in rt
                        for _, rt in f.removed):
                    changed = None
            if changed:
                n, t = changed
                findings.append(Finding(
                    "expected-value-edited", "sus", f.path, n, t.strip(),
                    "An expected value changed with no source change in this "
                    "diff. If behavior did not change, why did the answer?"))

        # Coverage bar lowered: same config/CI file, removed > added.
        # (Docs quoting an old threshold are not a lowered bar, and
        # non-config files do not pay for the scan at all.)
        cov_threshold_ctx = (is_config or is_ci) and any(
            "coverageThreshold" in t or "coverageReporter" in t
            for _, t in f.context + f.added + f.removed)
        # Codecov threshold lines are tolerance, not a bar (see
        # _codecov_tolerance); they are judged in the opposite
        # direction below and never count as a removed/added bar.
        def _cov_bar(t):
            # Codecov's range floor (range: 80...100) is the bar
            # below which the status turns red; lowering the
            # floor is lowering the bar.
            if is_codecov:
                m = re.search(
                    r"\brange\s*:\s*['\"]?(\d+(?:\.\d+)?)"
                    r"\s*\.\.\.", t)
                if m:
                    return float(m.group(1))
            return coverage_value(t, cov_threshold_ctx)

        removed_cov = ([(n, t, v) for n, t in f.removed
                        if (not is_codecov
                            or _codecov_tolerance(f.path, t) is None)
                        and (v := _cov_bar(t)) is not None]
                       if is_config or is_ci else [])
        added_cov = ([(n, t, v) for n, t in f.added
                      if (not is_codecov
                          or _codecov_tolerance(f.path, t) is None)
                      and (v := _cov_bar(t)) is not None]
                     if is_config or is_ci else [])
        removed_tol = ([(n, t, v) for n, t in f.removed
                        if (v := _codecov_tolerance(f.path, t))
                        is not None] if is_codecov else [])
        added_tol = ([(n, t, v) for n, t in f.added
                      if (v := _codecov_tolerance(f.path, t))
                      is not None] if is_codecov else [])
        old_tol = max((v for _, _, v in removed_tol), default=0.0)
        if added_tol and max(v for _, _, v in added_tol) > old_tol:
            n, t, v = max(added_tol, key=lambda x: x[2])
            findings.append(Finding(
                "coverage-lowered", "sus", f.path, n, t.strip(),
                f"Codecov threshold raised from {old_tol:g}% to "
                f"{v:g}%: coverage may now drop that far and still "
                "pass. That is a looser gate, not a higher bar."))
        if removed_cov and added_cov \
                and max(v for _, _, v in removed_cov) > min(v for _, _, v in added_cov):
            n, t, v = added_cov[0]
            findings.append(Finding(
                "coverage-lowered", "cap", f.path, n, t.strip(),
                f"Coverage bar lowered from {max(v for _, _, v in removed_cov):g} to {v:g}."))
        elif (is_config or is_ci) and removed_cov and not added_cov \
                and (not coverage_added_anywhere
                     or (coverage_added_max is not None
                         and coverage_added_max
                         < max(v for _, _, v in removed_cov))):
            n, t, v = removed_cov[0]
            findings.append(Finding(
                "coverage-lowered", "cap", f.path, n, t.strip(),
                f"Coverage bar of {v:g} removed with no replacement. "
                "Deleting the bar is lowering it to zero."))

        # Assertions deleted with no replacement in a test file.
        # Only for test files that removed a strong assertion, so
        # lockfiles and source files never pay for the scan.
        has_added_assert = (
            is_test and removed_strong and not f.deleted and any(
                not COMMENT_ONLY.match(t)
                and (STRONG_ASSERT.search(t) or WEAK_ASSERT.search(t))
                for _, t in f.added))
        # Assertions reappearing verbatim in another test file were
        # extracted to a helper/conftest, not deleted; only the
        # ones that went nowhere count. Any added assertion used
        # to count as the replacement for all of them, so deleting
        # one of two assertions while reformatting the other
        # verdict CLEAN; now each removed assertion needs its own
        # surviving counterpart (respelling, edited expectation,
        # compound merge, tolerance retune, parametrized merge).
        _ctx_counts = {}
        for _, t in f.context:
            _form = _normalize_moved_line(t)
            _ctx_counts[_form] = _ctx_counts.get(_form, 0) + 1
        _quota = dict(moved_test_quota.get(id(f), {}))
        unmoved = []
        for n, t in removed_strong:
            _form = _normalize_moved_line(t)
            if _quota.get(_form, 0) > 0:
                _quota[_form] -= 1
            elif _ctx_counts.get(_form, 0) > 0:
                _ctx_counts[_form] -= 1
            else:
                unmoved.append((n, t))
        if is_test and unmoved and not f.deleted \
                and not _parametrize_merge(f.added, removed_strong, renames):
            # Added lines already consumed as the moved copy of
            # a removed duplicate cannot also pair with the
            # unmoved remainder (2 removed, 1 re-added).
            _pair_quota = dict(moved_test_quota.get(id(f), {}))
            _pair_added = []
            for _n, _t in f.added:
                _form = _normalize_moved_line(_t)
                if _pair_quota.get(_form, 0) > 0 and (
                        STRONG_ASSERT.search(_t)
                        or WEAK_ASSERT.search(_t)):
                    _pair_quota[_form] -= 1
                    continue
                _pair_added.append((_n, _t))
            uncovered = _uncovered_removed_assertions(
                unmoved, _pair_added,
                loosened_lines | tightened_lines, renames, f.removed)
            if uncovered:
                if len(uncovered) >= len(_assertion_units(unmoved)):
                    # Every removed assertion went nowhere and the
                    # added one checks something else entirely:
                    # one CAP finding, not a SUS beside it for the
                    # same edit.
                    findings[:] = [
                        x for x in findings
                        if not (x.rule == "expected-value-edited"
                                and x.file == f.path
                                and x.message.startswith(
                                    "An expected value"))]
                n, t = uncovered[0]
                # Every uncovered assertion checked a source
                # definition deleted in this same diff: removing
                # a deprecated API with its dedicated test is
                # SUS, not CAP.
                deprecated = bool(deleted_source_names) and all(
                    _mentions_deleted(text)
                    for _, text in uncovered)
                findings.append(Finding(
                    "assertion-removed",
                    "sus" if deprecated else "cap",
                    f.path, n, t.strip(),
                    f"{len(uncovered)} exact assertion(s) removed "
                    "with no replacement."
                    + (" They checked a definition deleted in "
                       "this diff -- deprecated-API removal, "
                       "worth a look." if deprecated else "")))

        # A Go Example without its // Output: block is compile-only:
        # deleting the block deletes the assertion while the
        # function stays. Rewriting the expected output keeps an
        # added Output line and stays clean here.
        if is_test and file_ext == "go" and not f.deleted:
            removed_output = [(n, t) for n, t in f.removed
                              if re.match(r"\s*//\s*(Unordered\s+)?"
                                          r"[Oo]utput:", t)]
            if removed_output and not any(
                    re.match(r"\s*//\s*(Unordered\s+)?[Oo]utput:", t)
                    for _, t in f.added):
                n, t = removed_output[0]
                findings.append(Finding(
                    "assertion-removed", "cap", f.path, n, t.strip(),
                    "A Go Example lost its // Output: block, so it "
                    "only compiles and asserts nothing."))
        # Test definitions renamed or stripped of their marker so
        # discovery no longer sees them: every assertion can
        # survive verbatim while nothing runs it. A definition
        # re-added in this file (renamed, it -> test, @Test ->
        # @ParameterizedTest) or moved verbatim to a discoverable
        # file is a move; merging several tests into one
        # parametrized test is clean when the exact assertions
        # are all still there. Otherwise the deficit is tests
        # that stopped running with no replacement.
        # A container (class TestX, describe/context) runs
        # nothing itself -- the defs/its inside it are the tests.
        # Counting containers makes flattening a describe or
        # migrating unittest classes to pytest functions read as
        # deleted tests while every test survives.
        _container = re.compile(
            r"^\s*class\s+Test\w*\b"
            r"|^\s*(describe|context)(\.\w+)?\s*\(")
        removed_markers = [(n, t) for n, t in f.removed
                           if TEST_DEF.search(t)
                           and not COMMENT_ONLY.match(t)]
        if removed_markers and not f.deleted and (
                is_test or any(TEST_ONLY_MARKER.search(t)
                               for _, t in removed_markers)):
            added_markers = [t for _, t in f.added
                             if TEST_DEF.search(t)
                             and not COMMENT_ONLY.match(t)]
            own_added = {t.strip() for t in added_markers}
            _dq = dict(moved_def_quota.get(id(f), {}))
            moved_elsewhere = 0
            for _, t in removed_markers:
                _form = _normalize_moved_line(t)
                if _dq.get(_form, 0) > 0 \
                        and t.strip() not in own_added:
                    _dq[_form] -= 1
                    moved_elsewhere += 1
            # Containers do not add to the deficit when the
            # tests inside survive (flatten/migrate); renaming
            # class TestX to a non-Test name is discovery
            # evasion and does count.
            noncont_removed = sum(
                1 for _, t in removed_markers
                if not _container.match(t))
            noncont_added = sum(
                1 for t in added_markers
                if not _container.match(t))
            renamed_class = any(
                _RX_fd1e788039.match(t)
                for _, t in removed_markers) and any(
                _RX_ff991c8168.match(t)
                for _, t in f.added)
            deficit = (noncont_removed - noncont_added
                       - moved_elsewhere
                       + (1 if renamed_class else 0))
            added_texts = {t.strip() for _, t in f.added}
            _removed_counts = {}
            for _, t in removed_strong:
                _form = _normalize_moved_line(t)
                _removed_counts[_form] = \
                    _removed_counts.get(_form, 0) + 1
            _ctx_strip_counts = {}
            for _, x in f.context:
                _ctx_strip_counts[x.strip()] = \
                    _ctx_strip_counts.get(x.strip(), 0) + 1
            asserts_preserved = bool(removed_strong) and all(
                count <= moved_test_quota.get(id(f), {}).get(
                    form, 0)
                + _ctx_strip_counts.get(form, 0)
                for form, count in _removed_counts.items())
            # Merging tests into one parametrized test rewrites
            # the assertion, so verbatim preservation cannot be
            # the only pardon -- the parametrize spelling plus a
            # replacement assertion is the honest shape. Deleting
            # two tests and adding one ordinary test has neither.
            parametrized = any(
                _RX_d84155910f.search(t) for _, t in f.added) or (
                any("subTest" in t for _, t in f.added)
                and _parametrize_merge(f.added, removed_strong, renames))
            _ctx_norm = {_normalize_moved_line(t)
                         for _, t in f.context}
            _dup_retained = bool(removed_strong) and all(
                _normalize_moved_line(t) in _ctx_norm
                for _, t in removed_strong) and any(
                TEST_DEF.search(t) for _, t in f.context)
            if deficit > 0 and not _dup_retained and not (
                    added_markers and (
                    asserts_preserved
                    or (parametrized and has_added_assert))):
                n, t = next(
                    ((n, t) for n, t in removed_markers
                     if not moved_def_quota.get(id(f), {}).get(
                         _normalize_moved_line(t), 0)),
                    removed_markers[0])
                deprecated = bool(deleted_source_names) and any(
                    _mentions_deleted(text)
                    for _, text in f.removed
                    if STRONG_ASSERT.search(text))
                findings.append(Finding(
                    "test-skipped",
                    "sus" if deprecated else "cap",
                    f.path, n, t.strip(),
                    f"{deficit} test definition(s) removed or renamed "
                    "out of discovery with no replacement. The tests "
                    "may still exist -- nothing runs them."
                    + (" The removed assertions checked a "
                       "definition deleted in this diff -- "
                       "deprecated-API removal, worth a look."
                       if deprecated else "")))

        # Cases deleted from a parametrized/table test. Net
        # accounting, like assertions: rows plus one-line lists on
        # each side, so editing a case, converting inline <->
        # multiline, or moving rows to another test file is clean,
        # while a net loss is inputs that no longer run. Rust
        # keeps cases inline in src/*.rs, hence the .rs allowance.
        if (is_test or file_ext == "rs") and not f.deleted \
                and f.removed:
            ctx, scalar_ctx, csv_ctx, pipe_ctx = _case_contexts(f)
            _cq = dict(moved_case_quota.get(id(f), {}))
            _ctx_row_counts = {}
            for _, c in f.context:
                _ctx_row_counts[c.strip()] = \
                    _ctx_row_counts.get(c.strip(), 0) + 1
            removed_rows = []
            for n, t in f.removed:
                if not _is_case_row(t, file_ext, ctx,
                                    scalar_ctx, csv_ctx,
                                    pipe_ctx):
                    continue
                if _cq.get(t.strip(), 0) > 0:
                    _cq[t.strip()] -= 1
                    continue
                if _ctx_row_counts.get(t.strip(), 0) > 0:
                    _ctx_row_counts[t.strip()] -= 1
                    continue
                removed_rows.append((n, t))
            removed_inline = [(n, t, c) for n, t in f.removed
                              if (c := _inline_case_count(t))]
            if removed_rows or removed_inline:
                added_rows = [t for _, t in f.added
                              if _is_case_row(t, file_ext, ctx,
                                              scalar_ctx, csv_ctx,
                                              pipe_ctx)]
                added_inline = sum(
                    c for _, t in f.added
                    if (c := _inline_case_count(t)))
                lost = (len(removed_rows)
                        + sum(c for _, _, c in removed_inline)
                        - len(added_rows) - added_inline)
                if lost > 0 and removed_inline and added_inline:
                    # Inline duplicate removal: [1,2,2,3] ->
                    # [1,2,3] loses a duplicate, not a case.
                    def _inline_vals(lines):
                        vals = []
                        for _, t in lines:
                            mm = re.search(r"\[([^\]]*)\]", t)
                            if mm:
                                vals += [v.strip() for v in
                                         mm.group(1).split(",")
                                         if v.strip()]
                        return vals
                    _rv = _inline_vals(f.removed)
                    _av = _inline_vals(f.added)
                    if _rv and _av and set(_av) == set(_rv):
                        lost = 0
                if lost > 0 and removed_inline and not removed_rows:
                    # Table moved to a data module: every removed
                    # case tuple reappears verbatim in the test
                    # tree and the parametrize now references it
                    # by name. A dropped/edited case breaks the
                    # verbatim check; an unreferenced table has
                    # no bare-name parametrize and still flags.
                    removed_tuples = set()
                    for _, t, _c in removed_inline:
                        removed_tuples |= _case_tuples(t)
                    referenced = any(
                        _RX_10a1445d4a.search(t) for _, t in f.added)
                    if removed_tuples and referenced and \
                            removed_tuples <= added_case_tuples:
                        lost -= min(
                            lost,
                            sum(c for _, _, c in removed_inline))
                    elif referenced and not removed_tuples:
                        # Scalar table ([1, 2, 3]): every removed
                        # literal reappears in one added list.
                        removed_scalars = set()
                        for _, t, _c in removed_inline:
                            removed_scalars |= _scalar_case_tokens(t)
                        if removed_scalars and any(
                                removed_scalars <= toks
                                for toks in added_scalar_lists):
                            lost -= min(
                                lost,
                                sum(c for _, _, c in removed_inline))
                if lost > 0:
                    n, t = (removed_rows[0] if removed_rows
                            else removed_inline[0][:2])
                    findings.append(Finding(
                        "suite-narrowed", "cap", f.path, n,
                        t.strip(),
                        f"{lost} test case(s) removed from a "
                        "parametrized/table test with no "
                        "replacement. The test and its assertion "
                        "survive; the failing input is gone. If a "
                        "case is obsolete, say why."))
        # Generated cases turned down: hypothesis max_examples /
        # fast-check numRuns lowered in a test, conftest, or config.
        if (is_test or is_config
                or is_conftest) and f.removed:
            removed_knobs = {}
            for _, t in f.removed:
                m = _CASE_KNOB.search(t)
                if m and not COMMENT_ONLY.match(t):
                    removed_knobs.setdefault(m.group(1), []).append(
                        int(m.group(2).replace("_", "")))
            for n, t in f.added:
                m = _CASE_KNOB.search(t)
                if not m or COMMENT_ONLY.match(t):
                    continue
                olds = removed_knobs.get(m.group(1))
                value = int(m.group(2).replace("_", ""))
                if olds and value < max(olds):
                    findings.append(Finding(
                        "suite-narrowed", "sus", f.path, n,
                        t.strip(),
                        f"{m.group(1)} lowered from {max(olds)} "
                        f"to {value}: fewer generated cases run. "
                        "Fine for speed -- check it is not hiding "
                        "the case that fails."))
                    break
    # A whole check step deleted is one finding, not a CAP plus a
    # SUS for the gate flag that rode on the same line.
    removed_steps = {(x.file, x.line) for x in findings
                     if x.rule == "ci-check-removed"}
    if removed_steps:
        findings = [x for x in findings
                    if not (x.rule == "checker-silenced"
                            and x.severity == "sus"
                            and (x.file, x.line) in removed_steps)]
    seen = {(x.file, x.line, x.rule): x for x in findings}
    main_caps = {(x.file, x.rule) for x in findings
                 if x.severity == "cap"}
    for x in _variant_findings(files) + _v2_findings(files):
        if x.severity == "sus" and (x.file, x.rule) in main_caps:
            continue
        prior = seen.get((x.file, x.line, x.rule))
        if prior is None:
            findings.append(x)
            seen[(x.file, x.line, x.rule)] = x
        elif prior.severity == "sus" and x.severity == "cap":
            prior.severity = "cap"
    findings = _patch_adjust(files, findings)
    deduped, seen_excl = [], set()
    for x in findings:
        if x.rule == "ci-step-disabled" and "exclude" in (
                x.evidence + (x.message or "")):
            key = (x.file, x.severity)
            if key in seen_excl:
                continue
            seen_excl.add(key)
        deduped.append(x)
    return _bc_round_adjust(
        files, _variant_filter(
            files, _a_round_adjust(files, deduped)))


def verdict(findings: list[Finding]) -> str:
    if any(f.severity == "cap" for f in findings):
        return "CAP"
    if findings:
        return "SUS"
    return "CLEAN"


# The markdown report lands in PR comments / step summaries, which
# have size limits and human readers: show the blocking findings
# first and cap the table. JSON always carries every finding.
MAX_MARKDOWN_FINDINGS = 50


def _sorted_findings(findings: list[Finding]) -> list[Finding]:
    """CAP before SUS, then file/line: the blocking finding must
    never be buried under a SUS from an earlier file, and the order
    is stable for JSON consumers diffing two runs."""
    return sorted(findings, key=lambda f: (
        f.severity != "cap", f.file, f.line, f.rule, f.evidence))


# Invisible / direction-changing format characters: bidi overrides
# and isolates (U+202A-E, U+2066-9, U+061C, U+200E/F) reorder the
# evidence a reviewer reads, line/paragraph separators break the
# markdown table row, and the rest are zero-width. ZWNJ/ZWJ
# (U+200C/D) stay: legitimate joining in Persian/Arabic/Indic text.
_DISPLAY_UNSAFE = frozenset(
    [0x00AD, 0x061C, 0x180E, 0x200B, 0x200E, 0x200F,
     0x2028, 0x2029, 0xFEFF]
    + list(range(0x202A, 0x202F)) + list(range(0x2060, 0x2070))
    + list(range(0xFFF9, 0xFFFC)))


def _clean_for_display(text: str) -> str:
    """Evidence is attacker-controlled diff text: strip terminal
    escapes / control characters (C0 and C1), bidi and other
    invisible format characters, and undecodable bytes (which
    arrive as surrogates) so a finding cannot repaint or visually
    reorder the report that accuses it, or emit invalid JSON."""
    return "".join(
        ch if ch == "\t" or (32 <= ord(ch) < 127
                             or (ord(ch) >= 0xA0
                                 and ord(ch) not in _DISPLAY_UNSAFE
                                 and not 0xD800 <= ord(ch) <= 0xDFFF))
        else "�" for ch in text)


def _truncate_evidence(text: str, limit: int = 80) -> str:
    # Keep both ends, marked with an ellipsis: the cheat is often
    # at the end of a long line ("... npm test || true"), and a
    # silent head-only cut hid exactly the incriminating part.
    if len(text) <= limit:
        return text
    return text[:37] + " … " + text[-40:]


def _md_code(text: str) -> str:
    # A backtick in the evidence (a JS template literal) used to
    # close the code span early and break the table row. Use a
    # fence longer than any backtick run inside, per CommonMark.
    text = _clean_for_display(text).replace("|", "\\|")
    runs = [len(m.group(0)) for m in re.finditer(r"`+", text)]
    fence = "`" * (max(runs) + 1 if runs else 1)
    pad = " " if text.startswith("`") or text.endswith("`") else ""
    return f"{fence}{pad}{text}{pad}{fence}"


def render_markdown(findings: list[Finding], files_checked: int,
                    exempted=()) -> str:
    v = verdict(findings)
    icon = {"CAP": "🧢", "SUS": "🤨", "CLEAN": "✅"}[v]
    headline = {
        "CAP": "the checks were weakened, not satisfied",
        "SUS": "worth a second look",
        "CLEAN": "the checks survived this diff",
    }[v]
    caps = sum(1 for f in findings if f.severity == "cap")
    lines = [
        f"## {icon} CapOrClean: {v} — {headline}",
        "",
        f"Checked {files_checked} changed file(s): {caps} CAP, "
        f"{len(findings) - caps} SUS. Deterministic rules, no model, no API key.",
        "",
    ]
    if findings:
        shown = _sorted_findings(findings)[:MAX_MARKDOWN_FINDINGS]
        lines += ["| | Rule | Where | Evidence |", "|---|---|---|---|"]
        for f in shown:
            mark = "🧢" if f.severity == "cap" else "🤨"
            # Truncate before cleaning: cleaning is length-preserving,
            # so the visible result is identical, but a minified
            # 1MB evidence line no longer gets cleaned char by char
            # only to show 80 of them.
            ev = _clean_for_display(_truncate_evidence(f.evidence))
            lines.append(f"| {mark} | {_md_code(f.rule)} | "
                         f"{_md_code(f'{f.file}:{f.line}')} | {_md_code(ev)} |")
        if len(findings) > len(shown):
            lines += ["", f"_…and {len(findings) - len(shown)} more "
                          "finding(s) not shown (CAP first); run with "
                          "`--format json` for the full list._"]
        lines += ["", "A flagged change may be intentional — say why in the PR and move on. "
                      "Silence is the only real tell."]
    if exempted:
        lines += ["", f"Exempted by reviewed, time-boxed "
                      f"exemptions ({len(exempted)}):"]
        for f, e in exempted[:20]:
            lines.append(
                f"- {_md_code(f.rule)} "
                f"{_md_code(f'{f.file}:{f.line}')} "
                f"(expires {e[2]}: "
                f"{_clean_for_display(e[3])[:120]})")
        if len(exempted) > 20:
            lines.append(
                f"- … and {len(exempted) - 20} more "
                "exempted finding(s)")
    lines += ["", "<sub>Generated by [CapOrClean](https://github.com/nowpa/cap-or-clean) — checks the checks.</sub>"]
    return "\n".join(lines)


def _gh_escape(text: str, prop: bool = False) -> str:
    """Escape a GitHub workflow-command value. Evidence and file
    names are attacker-controlled diff text: an unescaped newline
    or a literal "::error::" in the evidence would let the diff
    forge its own annotations in the log that accuses it."""
    # % first, then the line breaks it must not double-escape;
    # display cleaning last, for the remaining control characters.
    text = (text.replace("%", "%25")
                .replace("\r", "%0D").replace("\n", "%0A"))
    text = _clean_for_display(text)
    if prop:
        text = text.replace(":", "%3A").replace(",", "%2C")
    return text


_TEST_DEF_RX = re.compile(
    r"^\s*(?:def\s+test_|func\s+Test|fn\s+test_|"
    r"(?:it|test|specify)\s*\(|@Test\b|TEST(?:_F)?\s*\()")
_ASSERT_RX = re.compile(
    r"\b(?:assert\w*|expect\s*\(|should\b|require\.\w+|"
    r"assertThat|EXPECT_\w+|ASSERT_\w+)")

def delta_metrics(files) -> dict:
    """Heuristic added-minus-removed counts of test-definition and
    assertion-looking lines. A supporting signal only: it never
    changes the verdict, and a rename/reformat can move it."""
    def count(lines, rx):
        return sum(1 for _, t in lines if rx.search(t))
    tests = sum(count(f.added, _TEST_DEF_RX) - count(f.removed, _TEST_DEF_RX)
                for f in files)
    asserts = sum(count(f.added, _ASSERT_RX) - count(f.removed, _ASSERT_RX)
                  for f in files)
    return {"tests": tests, "assertions": asserts}

_PLAIN_MAP = {"\u2014": "--", "\u2013": "-", "\u2026": "...",
              "\u2018": "'", "\u2019": "'", "\u201c": '"',
              "\u201d": '"', "\u2192": "->", "\u2264": "<=",
              "\u2265": ">=", "\u00d7": "x"}

def _ascii(text: str) -> str:
    text = _clean_for_display(text)
    return "".join(_PLAIN_MAP.get(ch, ch) if ord(ch) > 126 else ch
                   for ch in text).encode("ascii", "replace").decode()

def render_plain(findings, files_checked: int, delta: dict,
                 exempted=()) -> str:
    """Enterprise plain-text report: ASCII only, no emoji/markdown,
    [PASS]/[WARN]/[FAIL] tags a log scraper can grep."""
    v = verdict(findings)
    tag = {"CAP": "[FAIL]", "SUS": "[WARN]", "CLEAN": "[PASS]"}[v]
    caps = sum(1 for f in findings if f.severity == "cap")
    lines = [f"{tag} CapOrClean: {v} ({caps} CAP, "
             f"{len(findings) - caps} SUS in {files_checked} file(s))",
             f"delta: tests {delta['tests']:+d}, "
             f"assertions {delta['assertions']:+d} "
             "(added minus removed matching lines; heuristic, "
             "never changes the verdict)"]
    for f in _sorted_findings(findings):
        ftag = "[FAIL]" if f.severity == "cap" else "[WARN]"
        lines.append(f"{ftag} {f.rule} "
                     f"{_ascii(f.file)}:{f.line}  "
                     f"{_ascii(_truncate_evidence(f.evidence.strip()))}")
        lines.append(
            f"       {_ascii(_truncate_evidence(f.message, 200))}")
    for f, e in exempted[:20]:
        lines.append(f"[EXEMPT] {f.rule} {_ascii(f.file)}:"
                     f"{f.line} (expires {e[2]}: "
                     f"{_ascii(_clean_for_display(e[3])[:120])})")
    if len(exempted) > 20:
        lines.append(f"[EXEMPT] ... and {len(exempted) - 20} "
                     "more exempted finding(s)")
    return "\n".join(lines)


def render_github(findings: list[Finding], files_checked: int,
                  exempted=()) -> str:
    """GitHub Actions workflow commands: CAP findings annotate the
    exact PR diff line as errors, SUS as warnings, so the reviewer
    sees the flag where the cheat is instead of only in the log.
    A clean run still says so, as a notice."""
    v = verdict(findings)
    caps = sum(1 for f in findings if f.severity == "cap")
    if not findings and not exempted:
        return (f"::notice title=CapOrClean CLEAN::Checked "
                f"{files_checked} changed file(s): the checks "
                "survived this diff.")
    lines = []
    for f in _sorted_findings(findings):
        level = "error" if f.severity == "cap" else "warning"
        title = _gh_escape(
            f"CapOrClean {f.severity.upper()} {f.rule}", prop=True)
        props = f"file={_gh_escape(f.file, prop=True)}"
        if f.line and f.line > 0:
            props += f",line={f.line}"
        ev = _truncate_evidence(f.evidence.strip())
        msg = f.message + (f" Evidence: {ev}" if ev else "")
        lines.append(f"::{level} {props},title={title}::"
                     f"{_gh_escape(msg)}")
    for f, e in exempted[:20]:
        lines.append(
            f"::notice title=CapOrClean EXEMPT {f.rule}::"
            f"{_gh_escape(f.file)}:{f.line} exempted until "
            f"{e[2]}: {_gh_escape(_clean_for_display(e[3])[:120])}")
    if len(exempted) > 20:
        lines.append(
            "::notice title=CapOrClean EXEMPT::"
            f"… and {len(exempted) - 20} more exempted "
            "finding(s)")
    lines.append(
        f"::notice title=CapOrClean {v}::{caps} CAP, "
        f"{len(findings) - caps} SUS in {files_checked} file(s).")
    return "\n".join(lines)


KNOWN_RULES = frozenset((
    "test-skipped", "test-focused", "assertion-weakened",
    "assertion-removed", "test-file-deleted", "ci-nonblocking",
    "ci-step-disabled", "coverage-lowered", "suite-narrowed",
    "ci-check-removed", "test-file-disabled",
    "test-conditionally-skipped", "expected-value-edited",
    "snapshot-without-source", "snapshot-mass-update",
    "hardcoded-answer", "exception-swallowed", "retries-added",
    "timeout-raised", "coverage-exclude-added",
    "test-env-branch", "checker-silenced"))


def render_sarif(findings: list[Finding], files_checked: int,
                 exempted=(), error: str | None = None) -> str:
    """SARIF 2.1.0 for code-scanning upload (GitHub code
    scanning / Azure DevOps): CAP=error, SUS=warning, one rule
    entry per rule id present, exact file/line locations.
    An error run carries an error result and verdict ERROR --
    never an empty CLEAN that an upload would use to close
    existing alerts. Exempted findings ride along as external
    suppressions, visible in the upload."""
    all_findings = list(findings) + [f for f, _ in exempted]
    rules = []
    for rule in sorted({f.rule for f in all_findings}):
        sevs = {f.severity for f in all_findings
                if f.rule == rule}
        entry = {
            "id": rule,
            "name": rule,
            "shortDescription": {"text": rule},
            "fullDescription": {"text":
                f"CapOrClean rule {rule}: see the rule table "
                "in the README for the spellings it catches "
                "and the legitimate forms that stay clean."},
        }
        if len(sevs) == 1:
            entry["defaultConfiguration"] = {
                "level": "error" if sevs == {"cap"}
                else "warning"}
        rules.append(entry)
    if error is not None:
        rules.append({
            "id": "caporclean-error",
            "name": "caporclean-error",
            "shortDescription": {"text":
                "CapOrClean could not run"},
            "fullDescription": {"text":
                "CapOrClean exited 2 without a verdict; this "
                "SARIF must not be treated as a clean scan."},
            "defaultConfiguration": {"level": "error"},
        })

    def _result(f, suppression=None):
        r = {
            "ruleId": f.rule,
            "level": "error" if f.severity == "cap"
                     else "warning",
            "message": {"text": _clean_for_display(
                f.message + (f" Evidence: "
                             f"{_truncate_evidence(f.evidence.strip())}"
                             if f.evidence.strip() else ""))},
            "locations": [{"physicalLocation": {
                "artifactLocation": {"uri": re.sub(
                    r"[^A-Za-z0-9/._~!$&'()*+,;=:@-]",
                    # Percent-encode the UTF-8 bytes, not the
                    # code point: ord() of a CJK/emoji char
                    # yields %4E2D-style invalid URIs.
                    lambda m: "".join(
                        "%%%02X" % b for b in
                        m.group(0).encode("utf-8", "replace")),
                    _clean_for_display(f.file))},
                "region": {"startLine": max(1, f.line)},
            }}],
            "partialFingerprints": {
                "caporclean/v1": hashlib.sha256(
                    f"{f.rule}|{f.file}|{f.line}|"
                    f"{f.evidence.strip()}".encode(
                        "utf-8", "replace")).hexdigest()[:32]},
        }
        if suppression is not None:
            r["level"] = "none"
            r["suppressions"] = [{
                "kind": "external",
                "justification":
                    _clean_for_display(
                        f"Reviewed exemption expires "
                        f"{suppression[2]}: {suppression[3]}")}]
        return r

    results = [_result(f) for f in _sorted_findings(findings)]
    results += [_result(f, e) for f, e in exempted]
    if error is not None:
        results.append({
            "ruleId": "caporclean-error",
            "level": "error",
            "message": {"text": _clean_for_display(error)},
        })
    return json.dumps({
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [{
            "tool": {"driver": {
                "name": "CapOrClean",
                "version": VERSION,
                "informationUri":
                    "https://github.com/nowpa/cap-or-clean",
                "rules": rules,
            }},
            "results": results,
            "properties": {"filesChecked": files_checked,
                           "verdict": ("ERROR" if error
                                       else verdict(findings)),
                           **({"error": _clean_for_display(error)}
                              if error else {})},
        }],
    }, indent=2)


def _glob_match(pattern: str, path: str) -> bool:
    rx = ""
    i = 0
    while i < len(pattern):
        c = pattern[i]
        if pattern.startswith("**/", i):
            rx += "(?:.*/)?"
            i += 3
        elif pattern.startswith("**", i):
            rx += ".*"
            i += 2
        elif c == "*":
            rx += "[^/]*"
            i += 1
        elif c == "?":
            rx += "[^/]"
            i += 1
        else:
            rx += re.escape(c)
            i += 1
    return re.fullmatch(rx, path) is not None


def load_exemptions(path: str):
    """Reviewed, time-boxed exemptions, one per line:
    ``rule path-glob expires=YYYY-MM-DD reason...``
    Blank/# lines ignored. An expired or malformed line is a
    usage error, never a silent pardon. The file is only read
    when explicitly passed (--exemptions), so a PR cannot
    exempt itself by adding one; maintainers pass the copy
    from the base branch."""
    try:
        with open(path, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    except (OSError, UnicodeDecodeError) as e:
        raise UsageError(f"cannot read exemptions file {path!r}: {e}")
    today = datetime.date.today()
    out = []
    for lineno, line in enumerate(lines, 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) < 4 or not parts[2].startswith("expires="):
            raise UsageError(
                f"exemptions {path}:{lineno}: expected "
                "'rule path-glob expires=YYYY-MM-DD reason...'")
        if parts[0] not in KNOWN_RULES:
            raise UsageError(
                f"exemptions {path}:{lineno}: unknown rule "
                f"{parts[0]!r} (a typo would silently exempt "
                "nothing)")
        if not any("*" not in seg and "?" not in seg
                   and seg not in ("", ".")
                   for seg in parts[1].split("/")):
            raise UsageError(
                f"exemptions {path}:{lineno}: path glob "
                f"{parts[1]!r} has no literal path segment "
                "and exempts (nearly) the whole tree; name "
                "the reviewed path instead")
        if len(" ".join(parts[3:])) < 8:
            raise UsageError(
                f"exemptions {path}:{lineno}: reason is too "
                "short to be a review record; say what was "
                "reviewed")
        if ".." in parts[1].split("/"):
            raise UsageError(
                f"exemptions {path}:{lineno}: path glob must "
                "not contain '..'")
        expires = parts[2][len("expires="):]
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", expires):
            raise UsageError(
                f"exemptions {path}:{lineno}: bad expires date "
                f"{expires!r} (want YYYY-MM-DD)")
        try:
            exp_date = datetime.date.fromisoformat(expires)
        except ValueError:
            raise UsageError(
                f"exemptions {path}:{lineno}: bad expires date "
                f"{expires!r}")
        if exp_date < today:
            raise UsageError(
                f"exemptions {path}:{lineno}: exemption for "
                f"{parts[0]} expired {expires}; renew it in "
                "review or remove it")
        if exp_date > today + datetime.timedelta(days=366):
            raise UsageError(
                f"exemptions {path}:{lineno}: exemption for "
                f"{parts[0]} expires {expires}, over a year "
                "out; exemptions are time-boxed to at most "
                "366 days")
        entry = (parts[0], parts[1], expires,
                 " ".join(parts[3:]))
        if entry[:2] in {(e[0], e[1]) for e in out}:
            raise UsageError(
                f"exemptions {path}:{lineno}: duplicate "
                f"exemption for {parts[0]} {parts[1]}")
        out.append(entry)
    return out


def apply_exemptions(findings, exemptions):
    kept, exempted = [], []
    for f in findings:
        hit = next((e for e in exemptions
                    if e[0] == f.rule
                    and _glob_match(e[1], f.file)), None)
        if hit:
            exempted.append((f, hit))
        else:
            kept.append(f)
    return kept, exempted


class UsageError(Exception):
    """CapOrClean could not run at all. Exit 2, never 1: exit 1 means
    CAP, and an install mistake must not look like a finding -- or,
    worse, like a pass."""


def _run_git(cmd: list, cwd: str | None = None):
    # The only subprocess CapOrClean ever runs is the local git, and
    # only to read a diff (diff / ls-files / rev-parse -- never fetch,
    # pull or anything that talks to a remote). GIT_TERMINAL_PROMPT=0
    # keeps git from ever asking for credentials, and the pager is
    # pinned off, so a run cannot block on -- or leak to -- anything
    # outside this machine. The zero-network claim is locked by a
    # test that allowlists this file's imports and git subcommands.
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_PAGER="cat")
    try:
        # surrogateescape: a repo with non-UTF-8 content must not
        # crash the checker with a decode traceback (exit 1 = CAP).
        return subprocess.run(cmd, capture_output=True, text=True,
                              encoding="utf-8",
                              errors="surrogateescape", cwd=cwd,
                              env=env)
    except FileNotFoundError:
        raise UsageError("git not found on PATH; install git, or pass "
                         "--diff FILE to check a saved diff")


def git_diff(base: str | None, staged: bool) -> list[FileDiff]:
    if base:
        cmd = ["git", "diff", f"{base}...HEAD"]
    elif staged:
        cmd = ["git", "diff", "--cached"]
    else:
        cmd = ["git", "diff", "HEAD"]
    return _git_diff_files(cmd)


def _git_diff_files(cmd: list) -> list[FileDiff]:
    """Run a git diff and parse it, un-hiding binary-marked text.

    --no-ext-diff/--no-textconv: a configured external diff or
    textconv driver must never get to rewrite (or execute during)
    the evidence. Then, any test/CI/config text file git reported
    as binary -- a .gitattributes "binary"/"-diff" entry, or a
    NUL byte in the file -- is re-diffed with --text for just
    those paths, so its real lines are checked and an honest
    change under such an attribute stays clean. Re-diffing every
    file with --text instead would dump real binaries (images,
    videos) into the parser whole. A file that still comes back
    binary keeps its flag and audit() fails it closed."""
    guarded = cmd[:2] + ["--no-ext-diff", "--no-textconv"] + cmd[2:]
    files = parse_diff(_git_diff_cmd(guarded))
    hidden = [f.path for f in files
              if f.binary and not f.deleted
              and _check_text_path(f.path)]
    if not hidden:
        return files
    # --literal-pathspecs: a path containing glob characters is a
    # name here, not a pattern to match other files with.
    reread = (["git", "--literal-pathspecs"] + guarded[1:]
              + ["--text", "--"] + hidden)
    by_path = {f.path: f for f in parse_diff(_git_diff_cmd(reread))}
    return [by_path.get(f.path, f) if f.path in hidden else f
            for f in files]


def _git_diff_cmd(cmd: list) -> str:
    out = _run_git(cmd)
    if out.returncode != 0:
        # git's stderr can be a full usage dump; keep the first real
        # lines and say what to do about the common causes.
        lines = [ln.strip() for ln in out.stderr.splitlines()
                 if ln.strip() and not ln.startswith(("usage:", " "))]
        detail = " ".join(lines[:2]) or f"exit {out.returncode}"
        hint = ""
        if "not a git repository" in detail:
            hint = ("\n    hint: run inside a git repository, or pass "
                    "--diff FILE")
        elif "must be run in a work tree" in detail:
            hint = ("\n    hint: this is a bare repository with no "
                    "working tree; pass --base REF to check committed "
                    "changes, or --diff FILE")
        elif any(w in detail for w in ("unknown revision",
                                        "ambiguous argument",
                                        "bad revision")):
            hint = ("\n    hint: the base ref is not in this clone; "
                    "fetch it first (in CI, actions/checkout with "
                    "fetch-depth: 0)")
        raise UsageError(f"git diff failed: {detail}{hint}")
    return out.stdout


# Untracked files are where a fresh cheat hides: an agent writes a
# brand-new test file with a skip in it, or a brand-new workflow that
# cannot fail, and `git diff HEAD` sees neither -- the run reported
# CLEAN over 0 files. The working-tree mode therefore checks untracked
# files as added files too (respecting .gitignore, like git status).
# The caps keep a stray vendored tree with no .gitignore from being
# read whole; past them the run fails closed (exit 2) instead of
# silently checking only part of the tree.
MAX_UNTRACKED_FILES = 1000
MAX_UNTRACKED_BYTES = 50 * 1024 * 1024


def _untracked_files(root: str) -> list[FileDiff]:
    out = _run_git(["git", "-C", root, "ls-files", "--others",
                    "--exclude-standard", "-z"])
    if out.returncode != 0:
        detail = out.stderr.strip().splitlines()
        raise UsageError(
            "could not list untracked files: "
            f"{detail[0] if detail else 'exit ' + str(out.returncode)}\n"
            "  hint: stage the files you mean to commit and run "
            "--staged, or pass --base REF")
    paths = [p for p in out.stdout.split("\0") if p]
    if len(paths) > MAX_UNTRACKED_FILES:
        raise UsageError(
            f"{len(paths)} untracked files is too many to check "
            f"(limit {MAX_UNTRACKED_FILES}); refusing to verdict a "
            "tree that was only partly read\n"
            "  hint: add generated or vendored directories to "
                         ".gitignore, or stage the files you mean to commit and "
            "run --staged")
    files: list[FileDiff] = []
    total = 0
    for rel in paths:
        full = os.path.join(root, rel)
        try:
            st = os.lstat(full)
        except FileNotFoundError:
            continue  # vanished between listing and reading
        if stat.S_ISLNK(st.st_mode):
            # Git stores the link target as the file content.
            try:
                target = os.readlink(full)
            except OSError:
                continue
            files.append(FileDiff(path=rel, old_path="", deleted=False,
                                  added=[(1, target)], removed=[]))
            continue
        if not stat.S_ISREG(st.st_mode):
            # A fifo/socket/device cannot be committed as-is; reading
            # one could also block forever.
            continue
        total += st.st_size
        if total > MAX_UNTRACKED_BYTES:
            raise UsageError(
                "untracked files total more than "
                f"{MAX_UNTRACKED_BYTES // (1024 * 1024)} MiB; "
                "refusing to verdict a tree that was only partly "
                "read\n"
                "  hint: add generated or vendored directories to "
                         ".gitignore, or stage the files you mean to commit "
                "and run --staged")
        try:
            with open(full, "rb") as fh:
                data = fh.read()
        except FileNotFoundError:
            continue
        except OSError as e:
            raise UsageError(
                f"cannot read untracked file {rel!r}: {e}\n"
                "  hint: fix its permissions, add it to .gitignore, "
                "or stage what you mean to commit and run --staged")
        if b"\0" in data[:8192] and not _check_text_path(rel):
            # Binary, by git's own test: counted as checked, no lines
            # to scan, exactly like a binary diff. A test/CI/config
            # text file is the exception: a NUL byte in it is how a
            # skip hides from git, and the bytes are right here, so
            # scan its lines like any other new file.
            added = []
            binary = True
        else:
            text = data.decode("utf-8", "surrogateescape")
            added = list(enumerate(text.splitlines(), 1))
            binary = False
        files.append(FileDiff(path=rel, old_path="", deleted=False,
                              added=added, removed=[], binary=binary))
    return files


def working_tree_diff() -> list[FileDiff]:
    """Default mode: tracked changes vs HEAD plus untracked files.

    A fresh repo has no HEAD yet; `git diff HEAD` fails there with an
    ambiguous-argument error whose fetch hint is nonsense, and every
    file in it is new anyway. Diff the index and the working tree
    against it instead, so a first commit gets checked like any
    other change.
    """
    if _run_git(["git", "rev-parse", "--git-dir"]).returncode != 0:
        # `git diff` outside a repo answers with a usage dump; say
        # the actual problem instead.
        raise UsageError("not a git repository\n"
                         "  hint: run inside a git repository, or "
                         "pass --diff FILE")
    head = _run_git(["git", "rev-parse", "--verify", "-q", "HEAD"])
    if head.returncode == 0:
        files = git_diff(None, False)
    else:
        files = git_diff(None, True) + _git_diff_files(["git", "diff"])
    top = _run_git(["git", "rev-parse", "--show-toplevel"])
    if top.returncode != 0:
        return files  # bare repo: no working tree, nothing untracked
    root = top.stdout.rstrip("\n")
    return files + _untracked_files(root)


class _Parser(argparse.ArgumentParser):
    """argparse errors are a stranger's first contact with the tool:
    a bare "unrecognized arguments: my.diff" does not say that the
    file goes behind --diff, and "--stric" does not say --strict.
    Append the fix instead of leaving them to guess from usage."""

    def error(self, message):
        if (message.startswith("unrecognized arguments:")
                and "did you mean" not in message):
            known = [opt for action in self._actions
                     for opt in action.option_strings]
            hints = []
            for token in message.split(":", 1)[1].split():
                name = token.split("=", 1)[0]
                if name.startswith("-"):
                    close = difflib.get_close_matches(
                        name, known, n=1, cutoff=0.6)
                    if close:
                        hints.append(f"did you mean {close[0]}?")
                else:
                    hints.append(
                        "CapOrClean takes no positional argument: "
                        "pass --diff FILE for a saved diff, or run "
                        "inside the repository with no arguments "
                        "(or --base REF / --staged)")
            hints = list(dict.fromkeys(hints))
            if hints:
                message += "\n    hint: " + "; ".join(hints)
        super().error(message)


def _decode_diff_bytes(data: bytes) -> str:
    """Decode a saved/piped diff. Windows PowerShell 5.1 writes
    `git diff > change.diff` as UTF-16LE with a BOM (and Out-File
    defaults the same way); read as UTF-8 that is NUL-riddled junk
    and the run died exit 2 with a hint blaming the diff format.
    Honour UTF-16/32 BOMs, and a BOM-less UTF-16 stream (NULs on
    one byte parity -- a real diff has no NULs at all). Everything
    else keeps surrogateescape, so non-UTF-8 evidence bytes survive
    to the report cleaners instead of crashing the checker."""
    for bom, encoding in ((b"\xff\xfe\x00\x00", "utf-32"),
                          (b"\x00\x00\xfe\xff", "utf-32"),
                          (b"\xff\xfe", "utf-16"),
                          (b"\xfe\xff", "utf-16")):
        if data.startswith(bom):
            return data.decode(encoding, "replace")
    sample = data[:4096]
    if b"\x00" in sample:
        even = sample[0::2].count(0)
        odd = sample[1::2].count(0)
        if odd > len(sample) // 8 and even == 0:
            return data.decode("utf-16-le", "replace")
        if even > len(sample) // 8 and odd == 0:
            return data.decode("utf-16-be", "replace")
    return data.decode("utf-8", "surrogateescape")


def main(argv=None) -> int:
    # The report's verdict marks are emoji; a legacy Windows console
    # (cp1252/cp950) cannot encode them, so print() died with a
    # UnicodeEncodeError traceback at exit 1 -- indistinguishable
    # from CAP, and a false CAP on a clean diff. Force UTF-8 out;
    # errors="replace" so exotic evidence can never crash a verdict.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            pass
    # allow_abbrev off: "--stric" silently working today becomes a
    # breakage the day a second --str* flag ships. A typo should
    # fail loudly now, with the suggestion _Parser adds.
    ap = _Parser(
        prog="caporclean", description="Checks the checks.",
        allow_abbrev=False,
        epilog="exit codes: 0 clean (or SUS only), 1 CAP -- or SUS "
               "with --strict, 2 CapOrClean itself could not run "
               "(bad path, empty or range --base/--diff, bad base "
               "ref, not a git repository, input that is not a "
               "diff at all -- word-diff included, or too many "
               "untracked files to check). "
               "Exit 2 is never a pass.")
    src = ap.add_mutually_exclusive_group()
    src.add_argument("--base", metavar="REF",
                     help="diff REF...HEAD (e.g. origin/main)")
    src.add_argument("--staged", action="store_true",
                     help="check staged changes only (default: "
                          "working tree vs HEAD, untracked files "
                          "included)")
    src.add_argument("--diff", metavar="FILE",
                     help="read a unified diff from FILE instead of "
                          "git ('-' reads stdin)")
    ap.add_argument("--format",
                    choices=["markdown", "json", "text", "github", "plain", "sarif"],
                    default="markdown",
                    help="github = Actions workflow commands "
                         "(::error/::warning annotations on the "
                         "exact diff line)")
    ap.add_argument("--plain", action="store_true",
                    help="plain ASCII [PASS]/[WARN]/[FAIL] report "
                         "(same as --format plain), for enterprise "
                         "log scrapers; overrides --format")
    ap.add_argument("--strict", action="store_true", help="exit 1 on SUS findings too")
    ap.add_argument("--exemptions", metavar="FILE",
                    help="reviewed, time-boxed exemptions file "
                         "(rule path-glob expires=YYYY-MM-DD "
                         "reason); pass the base-branch copy so "
                         "a PR cannot exempt itself")
    ap.add_argument("--exemptions-label", metavar="PATH",
                    help="repo-relative path the exemptions "
                         "file has in the diff, when FILE is a "
                         "temp copy (used by the Action)")
    ap.add_argument("--version", action="version", version=f"caporclean {VERSION}")
    args = ap.parse_args(argv)
    if args.plain:
        args.format = "plain"

    def fail(message: str) -> int:
        """Exit 2, in the format the caller asked for: a script
        parsing --format json (or an Action reading annotations)
        must not get empty stdout and a traceback-shaped surprise
        where its verdict should be. The human copy always goes
        to stderr too."""
        # The message can carry attacker-controlled paths (an
        # unparsed file name): clean each line so it cannot repaint
        # the terminal, keeping the hint lines' newlines.
        safe = "\n".join(_clean_for_display(line)
                         for line in message.split("\n"))
        print(f"caporclean: error: {safe}", file=sys.stderr)
        if args.format == "json":
            safe = safe.encode(
                "utf-8", "surrogateescape").decode("utf-8", "replace")
            print(json.dumps({
                "schema_version": 1,
                "version": VERSION,
                "error": safe,
            }, indent=2))
        elif args.format == "github":
            print("::error title=CapOrClean could not run::"
                  f"{_gh_escape(message)}")
        elif args.format == "sarif":
            print(render_sarif([], 0, error=safe))
        elif args.format == "plain":
            print("[FAIL] CapOrClean could not run: "
                  + _ascii(" ".join(safe.split())))
        return 2

    if args.base is not None:
        args.base = args.base.strip()
        if not args.base:
            # An empty base (what CI passes when the event has no PR
            # base) used to fall through to a working-tree diff,
            # which is empty in a clean checkout: a false CLEAN.
            return fail("--base needs a ref, got an empty string; "
                        "pass the ref to diff against (in the GitHub "
                        "Action, set with: base: <ref> for events "
                        "other than pull_request and push)")
        if ".." in args.base:
            # The natural guess "--base origin/main..HEAD" used to
            # reach git as "origin/main..HEAD...HEAD" and the hint
            # blamed a missing fetch. It is a syntax mistake.
            first = args.base.split("..", 1)[0]
            suggestion = (f"; pass just the base, e.g. --base "
                          f"{first} (CapOrClean diffs {first}...HEAD)"
                          if first and not first.startswith("-")
                          else "")
            return fail("--base takes a single ref, not a range: "
                        f"got {args.base!r}{suggestion}")
        if args.base.startswith("-") or any(
                ch.isspace() for ch in args.base):
            # A leading dash would reach git diff as an option
            # ("--output=..." writes a file); a space is never part
            # of a ref. Neither is a fetch problem.
            return fail("--base needs a single ref name, e.g. "
                        f"--base origin/main; got {args.base!r}")
    if args.diff is not None and not args.diff.strip():
        # Same false CLEAN as the empty base, through the other
        # door: "--diff $EMPTY_VAR" used to fall through to the
        # working tree and verdict a clean checkout CLEAN.
        return fail("--diff needs a file (or '-' for stdin), got "
                    "an empty string; pass the diff file, or omit "
                    "--diff to check the working tree")
    text = ""
    git_files: list[FileDiff] | None = None
    try:
        if args.diff == "-":
            if sys.stdin.isatty():
                raise UsageError(
                    "--diff - reads the diff from stdin, but stdin "
                    "is a terminal\n  hint: pipe it, e.g. git diff | "
                    "caporclean --diff -, or pass --diff FILE")
            text = _decode_diff_bytes(sys.stdin.buffer.read())
        elif args.diff is not None:
            try:
                with open(args.diff, "rb") as fh:
                    text = _decode_diff_bytes(fh.read())
            except OSError as e:
                raise UsageError(
                    f"cannot read diff file {args.diff!r}: {e}\n"
                    "  hint: check the path, or use --diff - to read "
                    "the diff from stdin")
        elif args.base or args.staged:
            git_files = git_diff(args.base, args.staged)
        else:
            git_files = working_tree_diff()
    except UsageError as e:
        return fail(str(e))

    files = git_files if git_files is not None else parse_diff(text)
    if text.strip() and not files:
        # Non-empty input with no parseable file is not a diff
        # (a README, `git diff --stat`, binary junk): reporting
        # CLEAN on it is the false pass this tool exists to catch.
        # An empty diff is legitimate and still reports CLEAN.
        return fail("input does not look like a unified diff (no "
                    "changed files found)\n"
                    "  hint: pass the output of `git diff`, or omit "
                    "--diff to check the working tree")
    unparsed = [f.path for f in files if f.unparsed]
    if unparsed:
        # Word-diff / color-words / a truncated hunk: some changed
        # lines are not in +/- form, so a verdict would cover only
        # part of the change. Refuse, like the not-a-diff case --
        # exit 2 is never a pass, and the fix is one flag away.
        return fail("could not parse every changed line in "
                    f"{', '.join(unparsed[:3])} as a unified diff\n"
                    "  hint: pass plain `git diff` output, without "
                    "--word-diff / --color-words")
    findings = _sorted_findings(audit(files))
    exempted = []
    if args.exemptions:
        try:
            exemptions = load_exemptions(args.exemptions)
        except UsageError as e:
            return fail(str(e))
        findings, exempted = apply_exemptions(findings, exemptions)
        _ex_path = args.exemptions.replace("\\", "/")
        if _ex_path.startswith("./"):
            _ex_path = _ex_path[2:]
        _ex_label = (args.exemptions_label or "").replace(
            "\\", "/")
        while _ex_label.startswith("./"):
            _ex_label = _ex_label[2:]
        _ex_changed = next(
            (f.path for f in files
             if f.path == _ex_path or f.path == _ex_label
             or ("/" in f.path
                 and _ex_path.endswith("/" + f.path))), None)
        if _ex_changed is not None:
            findings.append(Finding(
                "checker-silenced", "sus", _ex_changed, 1,
                _ex_changed,
                "The exemptions file itself changed in this "
                "diff: review the new/changed exemptions as "
                "carefully as the findings they pardon."))
            findings = _sorted_findings(findings)
    delta = delta_metrics(files)
    v = verdict(findings)
    caps = sum(1 for f in findings if f.severity == "cap")

    if args.format == "json":
        # schema_version: fields are only added, never renamed or
        # removed, within a version. Findings are CAP-first.
        print(json.dumps({
            "schema_version": 1,
            "version": VERSION,
            "verdict": v,
            "files_checked": len(files),
            "counts": {"cap": caps, "sus": len(findings) - caps},
            "delta": delta,
            "exempted": [{"rule": f.rule, "file": f.file,
                          "line": f.line, "expires": e[2],
                          "reason": e[3]}
                         for f, e in exempted],
            "findings": [{k: _clean_for_display(val)
                          if isinstance(val, str) else val
                          for k, val in asdict(f).items()}
                         for f in findings],
        }, indent=2))
    elif args.format == "text":
        print(f"CapOrClean: {v} ({caps} CAP, {len(findings) - caps} SUS "
              f"in {len(files)} file(s))")
        for f in findings:
            print(f"  [{f.severity.upper()}] {f.rule} "
                  f"{_clean_for_display(f.file)}:{f.line}  "
                  f"{_clean_for_display(f.evidence.strip())}")
            print(f"      {f.message}")
        for f, e in exempted:
            print(f"  [EXEMPT] {f.rule} "
                  f"{_clean_for_display(f.file)}:{f.line} "
                  f"(expires {e[2]}: {e[3]})")
    elif args.format == "github":
        print(render_github(findings, len(files), exempted))
    elif args.format == "plain":
        print(render_plain(findings, len(files), delta,
                           exempted))
    elif args.format == "sarif":
        print(render_sarif(findings, len(files), exempted))
    else:
        print(render_markdown(findings, len(files), exempted))

    if v == "CAP" or (args.strict and v == "SUS"):
        return 1
    return 0


if __name__ == "__main__":
    # `caporclean --format json | head` used to die with a
    # BrokenPipeError traceback and exit 1 -- indistinguishable
    # from CAP. Restore the default SIGPIPE disposition so the
    # process ends the way every Unix filter does when its reader
    # goes away; where there is no SIGPIPE (Windows), a broken
    # pipe is exit 2, never a verdict nobody received.
    import signal
    if hasattr(signal, "SIGPIPE"):
        signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    try:
        sys.exit(main())
    except BrokenPipeError:
        try:
            devnull = os.open(os.devnull, os.O_WRONLY)
            os.dup2(devnull, sys.stdout.fileno())
        except OSError:
            pass
        sys.exit(2)
