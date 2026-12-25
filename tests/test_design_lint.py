"""CLI contracts and small Swift repositories for design-rule regressions."""

import hashlib
import importlib.machinery
import importlib.util
import json
import plistlib
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "bin/apple-design-lint"
loader = importlib.machinery.SourceFileLoader("apple_design_lint", str(SCRIPT))
spec = importlib.util.spec_from_loader(loader.name, loader)
lint = importlib.util.module_from_spec(spec)
loader.exec_module(lint)


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "ContentView.swift").write_text('import SwiftUI\nText("Hello")\n')
    return tmp_path


def swift(repo, text, file="ContentView.swift"):
    path = repo / file
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def run(repo, *args, expected=None):
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--path", str(repo), "--json", *args],
        capture_output=True,
        text=True,
    )
    if expected is not None:
        assert result.returncode == expected, result.stderr + result.stdout
    return result, json.loads(result.stdout) if result.stdout else None


def baseline(repo, data):
    (repo / ".design-lint-baseline.json").write_text(json.dumps(data))


def config(repo, data):
    (repo / ".design-lint.json").write_text(json.dumps(data))


def test_folder_works_as_an_argument_or_an_option(repo):
    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(repo), "--json"], capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["repo"] == str(repo.resolve())
    assert run(repo, expected=0)[1]["repo"] == str(repo.resolve())
    missing = subprocess.run([sys.executable, str(SCRIPT), str(repo / "nope")], capture_output=True)
    assert missing.returncode == 2


def test_empty_and_skipped_files(tmp_path):
    for file in (
        "Tests/Bad.swift",
        "UITests/Bad.swift",
        "Previews/Bad.swift",
        "build/Bad.swift",
        ".build/Bad.swift",
        "Pods/Bad.swift",
    ):
        swift(tmp_path, "Text(thing.summary)", file)
    result, report = run(tmp_path, expected=1)
    assert report["scanned_files"] == 0 and not report["passed"]
    assert "no Swift files" in result.stderr
    assert run(tmp_path, "--allow-empty", expected=0)[1]["passed"]


def test_json_contract_and_fingerprint(repo):
    source = '  Text("Title").fontWeight(.light)  '
    swift(repo, source)
    _, report = run(repo, expected=1)
    assert set(report) == {
        "app",
        "repo",
        "scanned_files",
        "findings",
        "new",
        "stale_baseline",
        "messages",
        "passed",
    }
    (finding,) = report["findings"]
    assert set(finding) == {"rule", "severity", "file", "line", "fingerprint", "message", "fix"}
    assert finding["line"] == 1 and finding["severity"] == "error"
    fp = hashlib.sha1(
        ("light-font-weight\0ContentView.swift\0" + source.strip()).encode()
    ).hexdigest()[:12]
    assert finding["fingerprint"] == fp and report["new"] == [fp]
    swift(repo, '\n\n\tText("Title").fontWeight(.light)\n')
    assert run(repo)[1]["new"] == [fp]


def test_identity_baseline_cannot_swap_one_violation_for_another(repo):
    swift(repo, 'Text("Old").fontWeight(.light)')
    (fp,) = run(repo)[1]["new"]
    run(repo, "--accept", fp, "--reason", "Approved old title", expected=0)
    entries = json.loads((repo / ".design-lint-baseline.json").read_text())
    assert entries["version"] == 2
    assert set(entries["entries"][0]) == {"rule", "file", "fingerprint", "reason", "added"}
    swift(repo, 'Text("New").fontWeight(.light)')
    before = (repo / ".design-lint-baseline.json").read_bytes()
    _, report = run(repo, expected=1)
    assert len(report["new"]) == 1 and report["stale_baseline"] == [fp]
    assert (repo / ".design-lint-baseline.json").read_bytes() == before
    _, report = run(repo, "--ratchet", expected=1)
    assert report["stale_baseline"] == []
    assert json.loads((repo / ".design-lint-baseline.json").read_text())["entries"] == []


def test_accept_multiple_requires_reason_and_valid_errors(repo):
    swift(
        repo,
        'Text("One").fontWeight(.light)\nText("Two").fontWeight(.thin)\nGeometryReader { proxy in Text("X") }',
    )
    report = run(repo)[1]
    fps = report["new"]
    run(repo, "--accept", *fps, expected=2)
    run(repo, "--accept", *fps, "--reason", " ", expected=2)
    run(repo, "--accept", "000000000000", "--reason", "bad", expected=2)
    advice = next(f["fingerprint"] for f in report["findings"] if f["severity"] == "advice")
    run(repo, "--accept", advice, "--reason", "bad", expected=2)
    run(repo, "--accept", *fps, "--reason", "Owner-approved type", expected=0)
    assert len(json.loads((repo / ".design-lint-baseline.json").read_text())["entries"]) == 2
    run(repo, "--accept", *fps, "--reason", "Repeated", expected=0)
    assert len(json.loads((repo / ".design-lint-baseline.json").read_text())["entries"]) == 2


@pytest.mark.parametrize(
    "data", [{"light-font-weight": 1}, {"version": 1, "counts": {"light-font-weight": 1}}]
)
def test_v1_needs_explicit_migration(repo, data):
    swift(repo, 'Text("Title").fontWeight(.light)')
    baseline(repo, data)
    before = (repo / ".design-lint-baseline.json").read_bytes()
    result, report = run(repo, expected=1)
    assert not report["passed"] and "baseline needs migration" in result.stderr
    run(repo, "--ratchet", expected=1)
    assert (repo / ".design-lint-baseline.json").read_bytes() == before
    run(repo, "--migrate-baseline", expected=0)
    (entry,) = json.loads((repo / ".design-lint-baseline.json").read_text())["entries"]
    assert entry["reason"] == "migrated from count baseline on " + lint.date.today().isoformat()
    assert entry["added"] == lint.date.today().isoformat()


def test_migration_refuses_excess_counts_and_is_atomic(repo):
    swift(repo, 'Text("One").fontWeight(.light)\nText("Two").fontWeight(.thin)')
    baseline(repo, {"light-font-weight": 1})
    before = (repo / ".design-lint-baseline.json").read_bytes()
    result, report = run(repo, "--migrate-baseline", expected=1)
    assert "light-font-weight: 2 > 1" in result.stderr
    assert len(report["new"]) == 2
    assert (repo / ".design-lint-baseline.json").read_bytes() == before
    run(repo, "--rule", "light-font-weight", "--migrate-baseline", expected=2)


def test_migration_ignores_advice_counts(repo):
    swift(repo, 'GeometryReader { proxy in Text("X") }')
    baseline(repo, {})
    run(repo, "--migrate-baseline", expected=0)
    assert json.loads((repo / ".design-lint-baseline.json").read_text()) == {
        "version": 2,
        "entries": [],
    }


@pytest.mark.parametrize(
    "directive",
    ["light-font-weight", "unknown-rule explanation", "", "allow-without-reason recursion"],
)
def test_bad_allow_always_fails(repo, directive):
    swift(repo, f'// design-lint:allow {directive}\nText("X")')
    _, report = run(repo, expected=1)
    (finding,) = report["findings"]
    assert finding["rule"] == "allow-without-reason"
    assert finding["fingerprint"] in report["new"]
    run(repo, "--accept", finding["fingerprint"], "--reason", "cannot", expected=2)
    config(repo, {"allow": {"allow-without-reason": ["*"]}})
    run(repo, "--rule", "gradient", expected=1)


def test_valid_allow_same_line_or_previous_only(repo):
    swift(
        repo,
        """// design-lint:allow light-font-weight Artwork title
Text("One").fontWeight(.thin)
Text("Two").fontWeight(.light) // design-lint:allow light-font-weight Artwork title
Text("Three").fontWeight(.light)
Text("Four").fontWeight(.light)
""",
    )
    # As with the original checker, a same-line allow also applies to the next line.
    _, report = run(repo, expected=1)
    assert [f["line"] for f in report["findings"]] == [5]


def test_structured_exceptions_and_old_allow(repo):
    swift(repo, 'Text("X").fontWeight(.thin)')
    config(
        repo,
        {
            "exceptions": [
                {
                    "rule": "light-font-weight",
                    "files": ["*.swift"],
                    "reason": "Artwork title",
                    "decided": "2026-11-26",
                    "source": "DESIGN.md#type",
                }
            ]
        },
    )
    assert run(repo, expected=0)[1]["findings"] == []
    config(repo, {"allow": {"light-font-weight": ["*.swift"]}})
    result, report = run(repo, expected=0)
    assert report["findings"] == [] and result.stderr.count("deprecated") == 1


@pytest.mark.parametrize(
    "field,value",
    [
        ("reason", None),
        ("reason", " "),
        ("decided", None),
        ("decided", "2026-02-30"),
        ("files", "*"),
        ("source", None),
        ("rule", "fake"),
    ],
)
def test_bad_structured_exception_is_usage_error(repo, field, value):
    entry = dict(
        rule="light-font-weight",
        files=["*"],
        reason="Allowed",
        decided="2026-11-26",
        source="DESIGN.md#type",
    )
    entry[field] = value
    config(repo, {"exceptions": [entry]})
    result, _ = run(repo, expected=2)
    assert "exceptions[0]" in result.stderr


# Each heuristic has a positive and a nearby valid alternative. Multi-line and
# sibling fixtures guard against file-wide proximity accidentally joining views.
CASES = [
    (
        "symbol-resized",
        'Image(systemName: "star")\n.resizable().scaledToFit()',
        'Image(systemName: "star").font(.headline).imageScale(.large)',
    ),
    (
        "symbol-resized",
        'Image(\n systemName: "star"\n).resizable().frame(width: metric, height: metric)',
        'Image(systemName: "star").frame(width: 24)',
    ),
    (
        "symbol-resized",
        "Image(systemName: symbol).resizable()",
        'Rectangle().background(Image(systemName: "film").resizable().frame(height: 200))',
    ),
    (
        "image-only-button-label",
        'Button { add() } label: {\n Image(systemName: "plus").font(.body)\n}',
        'Button("Add", systemImage: "plus") { add() }.labelStyle(.iconOnly)',
    ),
    (
        "image-only-button-label",
        'Button(action: add) { Image(systemName: "plus") }',
        'Button(action: add) { Image(systemName: "plus") }\n.accessibilityLabel("Add")',
    ),
    (
        "image-only-button-label",
        'Button(action: { add() }, label: { Image(systemName: "plus") }).padding()',
        'Button { add() } label: { Image(systemName: "plus"); Text("Add") }',
    ),
    (
        "image-only-button-label",
        'Button(action: add) { Image(systemName: "plus").foregroundStyle(.primary) }',
        'Button(action: add) { Image(systemName: "plus").accessibilityLabel("Add") }',
    ),
    (
        "hand-built-close",
        'Text("Title").toolbar { Button("Done", systemImage: "checkmark") { save() } }',
        'Text("Title").toolbar { Button("Done", systemImage: "checkmark", role: .confirm) { save() } }',
    ),
    (
        "hand-built-close",
        'ToolbarItem(placement: .cancellationAction) { Button { dismiss() } label: { Image(systemName: "xmark.circle.fill") } }',
        'Button { dismiss() } label: { Image(systemName: "xmark.circle.fill") }',
    ),
    (
        "hand-built-close",
        '.toolbar(id: "actions") { Button(action: dismiss) { Label("Close", systemImage: "xmark.circle") } }',
        '.toolbar { Button(role: .close) { dismiss() } label: { Image(systemName: "xmark") } }',
    ),
    (
        "hand-built-close",
        'ToolbarItemGroup { Button("Close", systemImage: "xmark", action: dismiss) }',
        '.toolbar { Button { log(Image(systemName: "xmark")) } label: { Text("Close") } }',
    ),
    (
        "framed-button",
        'Button("Save") { save() }.buttonStyle(.borderedProminent).frame(height: 44)',
        'Button("Save") { save() }.buttonStyle(.borderedProminent).controlSize(.large).buttonSizing(.flexible)',
    ),
    (
        "framed-button",
        'Button(action: save) { Text("Save") }.frame(width: 100, height: 44).buttonStyle(.glass)',
        'Button(action: save) { Text("Save").frame(height: 44) }.buttonStyle(.glass)',
    ),
    (
        "framed-button",
        'Button("Save", action: save).buttonStyle(.glassProminent).frame(height: 44.0, alignment: .center)',
        'Button("Save", action: save).buttonStyle(.bordered)\nText("Other").frame(height: 44)',
    ),
    (
        "framed-button",
        'Button("Save", action: save).buttonStyle(.bordered).frame(height: 44)',
        'VStack { Button("Save", action: save).buttonStyle(.bordered) }.frame(height: 44)',
    ),
    (
        "framed-button",
        'Button("Save", action: save).buttonStyle(.bordered).frame(width: 100, height: 44)',
        'Button("Save", action: save).buttonStyle(.bordered).frame(height: customHeight)',
    ),
    (
        "icon-only-toolbar-item",
        'ToolbarItemGroup(placement: .topBarTrailing) {\n    Button {\n        show = true\n    } label: {\n        Image(systemName: "plus")\n    }\n}',
        'ToolbarItemGroup(placement: .topBarTrailing) {\n    Button("Import", systemImage: "plus") {\n        show = true\n    }\n}',
    ),
    (
        "icon-only-toolbar-item",
        'ToolbarItem(placement: .topBarTrailing) {\n    Button(action: add) {\n        Image(systemName: "bookmark")\n    }\n}',
        'ToolbarItem(placement: .topBarTrailing) {\n    Button("Add Bookmark", systemImage: "bookmark", action: add)\n}',
    ),
    (
        "light-font-weight",
        'Text("X").fontWeight(.ultraLight)',
        'Image(systemName: "sun.max").fontWeight(.light)',
    ),
    (
        "light-font-weight",
        'Text("X").font(.system(.body, weight: .thin))',
        'Text("X").fontWeight(.regular)',
    ),
    (
        "light-font-weight",
        "let title = Font.body.weight(.light)",
        "let title = Font.body.weight(.medium)",
    ),
    (
        "light-font-weight",
        'Text("X").font(.headline.weight(.heavy))',
        'Text("X").font(.headline.weight(.bold))',
    ),
    (
        "uppercase-label",
        "Text(title.uppercased())\n .tracking(2)",
        'Text(title.uppercased())\nText("Other").tracking(2)',
    ),
    (
        "uppercase-label",
        'Text("Title").textCase(.uppercase).kerning(1)',
        'Text("Title").textCase(.uppercase)',
    ),
    (
        "decorative-hue",
        'Text("X").foregroundStyle(.purple)',
        'Text("X").foregroundStyle(.secondary)',
    ),
    ("decorative-hue", "Circle().fill(Color.brown)", "Circle().fill(Color.orange)"),
    (
        "material-on-content",
        'VStack { Text("X") }\n.background(.regularMaterial, in: .rect(cornerRadius: 12))\n.overlay { RoundedRectangle(cornerRadius: 12).stroke(.gray, lineWidth: 2) }',
        'VStack { Text("X") }.background(.regularMaterial)\nRoundedRectangle(cornerRadius: 12).stroke(.gray, lineWidth: 2)',
    ),
    (
        "custom-nav-header",
        'VStack { HStack { Text("Library").font(.largeTitle); Spacer() } }.toolbar(.hidden, for: .navigationBar)',
        'Text("Movie").toolbar(.hidden, for: .navigationBar)',
    ),
    (
        "custom-nav-header",
        'HStack { Text("Library").font(.title2) }.navigationBarHidden(true)',
        'HStack { Text("Library").font(.title2) }.navigationBarHidden(false)',
    ),
    (
        "custom-nav-header",
        'HStack { Text("Library").font(.headline) }.toolbarVisibility(.hidden, for: .navigationBar)',
        'HStack { Text("Library").font(.headline) }.toolbarVisibility(.hidden, for: .tabBar)',
    ),
    (
        "size-class-shell",
        '@Environment(\\.horizontalSizeClass) var sizeClass\nif sizeClass == .regular { NavigationSplitView { Text("X") } detail: { Text("Y") } }',
        'if horizontalSizeClass == .regular { LazyVGrid(columns: columns) { Text("X") } }',
    ),
    (
        "size-class-shell",
        'if horizontalSizeClass == .regular { TabView { Text("X") }.tabViewStyle(.sidebarAdaptable) }',
        'TabView { Text("X") }.tabViewStyle(.sidebarAdaptable)',
    ),
    (
        "size-class-shell",
        "if horizontalSizeClass == .compact {\n    TabShell()\n} else {\n    SidebarNavigation()\n}",
        'if horizontalSizeClass == .compact {\n    VStack { Text("X") }\n} else {\n    HStack { Text("X") }\n}',
    ),
    (
        "custom-segmented-control",
        "ForEach(options) { option in Button { selection = option } label: { Text(option).background(selection == option ? Color.primary : Color.clear, in: Capsule()) } }",
        "ForEach(options) { option in Button { open(option) } label: { Text(option).background(.primary, in: Capsule()) } }",
    ),
    (
        "hand-drawn-progress",
        "Circle().trim(from: 0, to: progress).stroke(.primary)",
        "Circle().stroke(.primary)",
    ),
    (
        "hand-drawn-progress",
        "Capsule().frame(width: geometry.size.width * progress)",
        "Capsule().frame(width: geometry.size.width * 0.5)",
    ),
    (
        "duration-animation",
        'Text("X").animation(.easeInOut(duration: 0.2), value: selected)',
        'Text("X").animation(.snappy, value: selected)',
    ),
    (
        "duration-animation",
        "withAnimation(.linear(duration: 0.2)) { selected.toggle() }",
        "withAnimation(.linear(duration: 10).repeatForever()) { clock.start() }",
    ),
    (
        "geometry-reader",
        'GeometryReader { geometry in Text("X") }',
        'Text("X").onGeometryChange(for: CGFloat.self) { $0.size.width } action: { width = $0 }',
    ),
    ("custom-blur", 'Text("X").blur(radius: 8)', 'Text("X").background(.regularMaterial)'),
    (
        "custom-blur",
        "UIVisualEffectView(effect: UIBlurEffect(style: .light))",
        'Text("UIVisualEffectView(effect: nil)")',
    ),
    (
        "custom-drawer",
        'VStack { Text("Drawer") }.offset(y: translation).gesture(DragGesture().onChanged { translation = $0.translation.height })',
        'VStack { Text("Drawer") }.offset(y: translation)\nText("Other").gesture(DragGesture())',
    ),
    (
        "legacy-haptics",
        "UIImpactFeedbackGenerator(style: .medium).impactOccurred()",
        'Text("X").sensoryFeedback(.success, trigger: saved)',
    ),
    (
        "fold-helper",
        "struct HingeGeometry { let bounds: CGRect }",
        "struct SonarrRootFolder { let title: String }",
    ),
    ("backend-prose-text", "Text(item.summary)", "Text(verbatim: item.summary)"),
    (
        "backend-prose-text",
        "Text(markdown)",
        "Text(try! AttributedString(markdown: item.markdown))",
    ),
]


@pytest.mark.parametrize(
    "rule,hit,miss", CASES, ids=[f"{i}-{row[0]}" for i, row in enumerate(CASES)]
)
def test_new_rule_hit_and_near_miss(repo, rule, hit, miss):
    swift(repo, hit)
    report = run(repo, "--rule", rule)[1]
    assert [f["rule"] for f in report["findings"]] == [rule], report
    assert report["passed"] == (lint.BY_ID[rule]["severity"] == "advice")
    swift(repo, miss)
    assert run(repo, "--rule", rule, expected=0)[1]["findings"] == []


@pytest.mark.parametrize(
    "file,enabled,disabled,expected_line",
    [
        (
            "App/Info.plist",
            plistlib.dumps({"UIDesignRequiresCompatibility": True}),
            plistlib.dumps({"UIDesignRequiresCompatibility": False}),
            5,
        ),
        (
            "App/Info-Release.plist",
            plistlib.dumps({"UIDesignRequiresCompatibility": True}, fmt=plistlib.FMT_BINARY),
            plistlib.dumps(
                {"other": {"UIDesignRequiresCompatibility": True}}, fmt=plistlib.FMT_BINARY
            ),
            1,
        ),
        (
            "project.yml",
            b"settings:\n  INFOPLIST_KEY_UIDesignRequiresCompatibility: true\n",
            b"settings:\n  INFOPLIST_KEY_UIDesignRequiresCompatibility: false\n  # INFOPLIST_KEY_UIDesignRequiresCompatibility: YES\n",
            2,
        ),
        (
            "Config/App.xcconfig",
            b"INFOPLIST_KEY_UIDesignRequiresCompatibility[sdk=iphoneos*] = YES // temporary\n",
            b"INFOPLIST_KEY_UIDesignRequiresCompatibility = NO\n// INFOPLIST_KEY_UIDesignRequiresCompatibility = YES\n",
            1,
        ),
        (
            "App.xcodeproj/project.pbxproj",
            b'\t"INFOPLIST_KEY_UIDesignRequiresCompatibility[sdk=iphoneos*]" = "YES";\n',
            b"/*\nINFOPLIST_KEY_UIDesignRequiresCompatibility = YES;\n*/\nINFOPLIST_KEY_UIDesignRequiresCompatibility = NO;\n",
            1,
        ),
    ],
)
def test_design_requires_compatibility(repo, file, enabled, disabled, expected_line):
    rule = "design-requires-compatibility"
    path = repo / file
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(enabled)
    (finding,) = run(repo, "--rule", rule, expected=1)[1]["findings"]
    assert (finding["rule"], finding["file"], finding["line"], finding["severity"]) == (
        rule,
        file,
        expected_line,
        "error",
    )
    path.write_bytes(disabled)
    assert run(repo, "--rule", rule, expected=0)[1]["findings"] == []
    path.write_bytes(enabled)
    config(
        repo,
        {
            "exceptions": [
                {
                    "rule": rule,
                    "files": [file],
                    "reason": "Temporary migration fixture",
                    "decided": "2026-12-06",
                    "source": "docs/design.md#look",
                }
            ]
        },
    )
    assert run(repo, "--rule", rule, expected=0)[1]["findings"] == []


@pytest.mark.parametrize(
    "rule,source,line",
    [
        (
            "toolbar-manual-spacer",
            "content.toolbar {\n    ToolbarItem {\n        Spacer()\n    }\n}",
            3,
        ),
        (
            "toolbar-manual-spacer",
            "ToolbarItemGroup(placement: .bottomBar) {\n    UIBarButtonItem.fixedSpace(12)\n}",
            2,
        ),
        (
            "toolbar-manual-spacer",
            'content.toolbar(id: "actions") {\n    if editing {\n        .fixedSpace\n    }\n}',
            3,
        ),
        (
            "toolbar-no-visibility-priority",
            "content.toolbar {\n    ToolbarItem { Button {} }\n    ToolbarItemGroup { Button {}; Button {}; Button {} }\n}",
            1,
        ),
        (
            "toolbar-no-visibility-priority",
            'content.toolbar(id: "actions") {\n    ToolbarItem(id: "save") {}\n    ToolbarItem(id: "new") {}\n    ToolbarItem(id: "edit") {}\n    ToolbarItem(id: "delete") {}\n}',
            1,
        ),
    ],
)
def test_glass_and_toolbar_advice_hit_and_inline_allow(repo, rule, source, line):
    swift(repo, source)
    (finding,) = run(repo, "--rule", rule, expected=0)[1]["findings"]
    assert (finding["rule"], finding["line"], finding["severity"]) == (rule, line, "advice")
    lines = source.splitlines()
    lines.insert(line - 1, f"// design-lint:allow {rule} Intentional fixture")
    swift(repo, "\n".join(lines))
    assert lint.scan(repo, rule)[0] == []


@pytest.mark.parametrize(
    "rule,source",
    [
        (
            "toolbar-manual-spacer",
            "content.toolbar { ToolbarItemGroup { Button {} } ; ToolbarSpacer(.fixed) }\nHStack { Spacer() }",
        ),
        (
            "toolbar-manual-spacer",
            'content.toolbar { ToolbarItem { Button(action: open) { HStack { Spacer(); Text("Open") } } } }',
        ),
        (
            "toolbar-manual-spacer",
            'content.toolbar { /* Spacer() */ ToolbarItem { Text("UIBarButtonItem.fixedSpace") } }',
        ),
        (
            "toolbar-manual-spacer",
            "content.toolbar { ToolbarItemGroup(placement: .keyboard) { Button {}; Spacer(); Button {} } }",
        ),
        (
            "toolbar-no-visibility-priority",
            "content.toolbar { ToolbarItem {}.visibilityPriority(.high); ToolbarItem {}; ToolbarItem {}; ToolbarItem {} }",
        ),
        (
            "toolbar-no-visibility-priority",
            "content.toolbar { ToolbarItem { Button {}; Button {}; Button {}; Button {} } }",
        ),
        (
            "toolbar-no-visibility-priority",
            "content.toolbar { ToolbarItemGroup { Menu { Button {}; Button {}; Button {}; Button {} } } }",
        ),
        (
            "toolbar-no-visibility-priority",
            "content.toolbar { if editing { ToolbarItem {}; ToolbarItem {} } else { ToolbarItem {}; ToolbarItem {} } }",
        ),
        (
            "toolbar-no-visibility-priority",
            "content.toolbar { ToolbarItem {}; ToolbarItem {} }.toolbar { ToolbarItem {}; ToolbarItem {} }",
        ),
        (
            "toolbar-no-visibility-priority",
            "content.toolbar { ToolbarItem {}; ToolbarItemGroup(placement: .keyboard) { Button {}; Button {}; Button {} } }",
        ),
    ],
)
def test_glass_and_toolbar_advice_near_misses(repo, rule, source):
    swift(repo, source)
    assert lint.scan(repo, rule)[0] == []


def test_toolbar_overflow_priority_stays_in_its_block(repo):
    rule = "toolbar-no-visibility-priority"
    swift(
        repo,
        "content\n"
        "    .toolbar { ToolbarItem {}.visibilityPriority(.high) }\n"
        "    .toolbar { ToolbarItem {}; ToolbarItem {}; ToolbarItem {}; ToolbarItem {} }",
    )
    (finding,) = lint.scan(repo, rule)[0]
    assert finding["line"] == 3


def test_native_check_answers_fold_helper(repo):
    source = "struct FoldColumns { let width: CGFloat }\n"
    swift(repo, "// native-check: ArrangementView\n" + source)
    assert [f["rule"] for f in run(repo, "--rule", "fold-helper")[1]["findings"]] == ["fold-helper"]
    swift(
        repo,
        "// native-check: tried ArrangementView; it can't sit inside a ScrollView\n" + source,
    )
    assert run(repo, "--rule", "fold-helper", expected=0)[1]["findings"] == []


def test_native_check_answers_native_first_advice_only(repo):
    swift(
        repo,
        "// native-check: tried .sensoryFeedback; it needs a view-owned trigger\n"
        "UIImpactFeedbackGenerator(style: .light).impactOccurred()\n"
        "let v = UIVisualEffectView(effect: nil)\n",
    )
    assert run(repo, "--rule", "legacy-haptics", expected=0)[1]["findings"] == []
    # The reason is about haptics, so it doesn't answer the blur advice (2026-12-19).
    findings = run(repo, "--rule", "custom-blur", expected=0)[1]["findings"]
    assert [f["rule"] for f in findings] == ["custom-blur"]
    swift(repo, "// native-check: tried Text; it can't\n.glassEffect(.regular)\n")
    assert run(repo, "--rule", "glass-in-content", expected=1)[1]["findings"]


def test_new_rules_ignore_comments_and_strings(repo):
    swift(
        repo,
        r'''// GeometryReader { proxy in Text(item.body) }
/* Text("X").fontWeight(.thin)
   /* Circle().trim(from: 0, to: progress) */
*/
let sample = "Text(item.summary).foregroundStyle(.pink)"
let raw = #"UIImpactFeedbackGenerator()"#
let multiline = """
GeometryReader { proxy in Text(item.note) }
"""
''',
    )
    report = run(repo)[1]
    assert not [f for f in report["findings"] if f["rule"] in {row[0] for row in CASES}]


def test_rules_all_have_metadata():
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--rules"], capture_output=True, text=True, check=True
    )
    for rule in lint.RULES:
        assert rule["id"] in result.stdout and rule["severity"] in {"error", "advice"}
        assert rule["why"] and rule["fix"]
        assert "\n" not in rule["why"]
    assert "Fix:" in result.stdout


def test_rule_filter_cannot_ratchet_other_rules(repo):
    run(repo, "--rule", "gradient", "--ratchet", expected=2)


def test_chrome_content_near_miss(repo):
    swift(
        repo,
        'struct PlayerControls { var body: some View { Text("X").background(.regularMaterial).overlay { Circle().stroke(.white) }.blur(radius: 2).tint(.purple) } }',
    )
    report = run(repo)[1]
    assert not [
        f
        for f in report["findings"]
        if f["rule"] in {"decorative-hue", "material-on-content", "custom-blur"}
    ]


@pytest.mark.parametrize(
    "rule,source",
    [
        (r["id"], sample)
        for r, sample in zip(
            lint.RULES[:16],
            [
                'Text("X").glassEffect()',
                "LinearGradient(colors: [.red, .blue], startPoint: .top, endPoint: .bottom)",
                'Text("X").tint(.purple)',
                'Text("X").font(.system(size: 20))',
                'Text("X").minimumScaleFactor(0.5)',
                "let width = UIScreen.main.bounds.width",
                "let inset = safeAreaInsets.left * 2",
                'Text("X").frame(width: 400)',
                'Text("X").toolbarBackground(.red)',
                'Image(systemName: "gearshape")',
                'Text("Loading...")',
                'Text("X").shadow(radius: 2)',
                "Circle().stroke(.gray, lineWidth: 1)",
                'ToolbarItem(placement: .primaryAction) { Image(systemName: "plus") }',
                'Text("X").onTapGesture { save() }',
                "Text(item.codec)",
            ],
        )
    ],
)
def test_every_original_rule_retains_its_match(repo, rule, source):
    swift(repo, source)
    assert run(repo, "--rule", rule, expected=1)[1]["findings"][0]["rule"] == rule


def test_property_chain_and_conditional_hues(repo):
    swift(repo, "content.tint(selected ? Color.purple : .primary)")
    assert run(repo, "--rule", "decorative-hue", expected=1)[1]["findings"]
    swift(repo, "content.background(.regularMaterial).overlay { Circle().stroke(.gray) }")
    assert run(repo, "--rule", "material-on-content", expected=1)[1]["findings"]


def test_keyboard_press_is_not_a_drawer(repo):
    swift(
        repo,
        "RoundedRectangle(cornerRadius: 12).offset(y: isPressed ? 1 : 0).gesture(DragGesture(minimumDistance: 0).onChanged { _ in isPressed = true })",
    )
    assert run(repo, "--rule", "custom-drawer", expected=0)[1]["findings"] == []


def test_image_renderer_frame_is_not_a_column(repo):
    swift(
        repo,
        "let r = ImageRenderer(content: image.resizable().frame(width: 400, height: 600))\nText(x).frame(width: 400)\n",
    )
    findings = run(repo, "--rule", "fixed-wide-frame", expected=1)[1]["findings"]
    assert [f["line"] for f in findings] == [2]


def test_ambient_animation_is_not_interactive(repo):
    swift(repo, "withAnimation(.linear(duration: 2).repeatForever()) { phase = 1 }")
    assert run(repo, "--rule", "duration-animation", expected=0)[1]["findings"] == []


SPLIT_PICKER = r"""
struct ModePicker: View {
    @Binding var selection: Mode
    var body: some View {
        HStack {
            ForEach(Mode.allCases, id: \.self) { mode in
                ModeButton(mode: mode, isSelected: selection == mode) {
                    withAnimation(.snappy) { selection = mode }
                }
            }
        }
        .background(.regularMaterial, in: Capsule())
        .overlay { Capsule().stroke(.primary, lineWidth: 1) }
    }
}
struct ModeButton: View {
    let mode: Mode
    let isSelected: Bool
    let action: () -> Void
    var body: some View {
        Button(action: action) {
            Text(mode.title)
                .background(ModeHighlight(isSelected: isSelected))
        }
    }
}
struct ModeHighlight: View {
    let isSelected: Bool
    var body: some View {
        if isSelected { Capsule().fill(.primary) }
    }
}
"""


def test_segmented_control_follows_local_selection_background(repo):
    swift(repo, SPLIT_PICKER)
    _, report = run(repo, "--rule", "custom-segmented-control", expected=0)
    (finding,) = report["findings"]
    assert finding["severity"] == "advice" and finding["line"] == 6
    assert "Picker" in finding["fix"] and report["new"] == []


@pytest.mark.parametrize(
    "before,after",
    [
        ("selection = mode", "open(mode)"),
        ("isSelected: selection == mode", "isSelected: false"),
        (".background(ModeHighlight(isSelected: isSelected))", ".background(.primary)"),
        ("ModeHighlight(isSelected: isSelected)", "ModeHighlight(isSelected: true)"),
        ("ForEach(Mode.allCases", "ForEach(rows"),
        (".overlay { Capsule().stroke(.primary, lineWidth: 1) }", ""),
    ],
)
def test_segmented_control_requires_connected_picker_evidence(repo, before, after):
    swift(repo, SPLIT_PICKER.replace(before, after))
    assert run(repo, "--rule", "custom-segmented-control", expected=0)[1]["findings"] == []


def test_segmented_control_can_draw_highlight_inside_button_struct(repo):
    swift(
        repo,
        SPLIT_PICKER.replace(
            "ModeHighlight(isSelected: isSelected)",
            "isSelected ? Capsule().fill(.primary) : Capsule().fill(.clear)",
        ),
    )
    assert len(run(repo, "--rule", "custom-segmented-control", expected=0)[1]["findings"]) == 1


TOP_BAR = """
struct Screen: View {
    var body: some View {
        VStack {
            topBar
            Text("Content")
        }
        .sheet(isPresented: $showSheet) {
            Text("Sheet").toolbar { ToolbarItem { Button("Done") { close() } } }
        }
    }
    private var topBar: some View {
        HStack {
            Button { settings() } label: { Image(systemName: "gear") }
            Spacer()
            ShareLink(item: message) { Image(systemName: "square.and.arrow.up") }
        }
    }
}
"""


def test_custom_top_bar_property_despite_sheet_toolbar(repo):
    swift(repo, TOP_BAR)
    _, report = run(repo, "--rule", "custom-top-bar", expected=0)
    (finding,) = report["findings"]
    assert finding["severity"] == "advice" and finding["line"] == 12
    assert ".toolbar" in finding["fix"] and report["new"] == []
    # No hidden navigation bar: keep the separate error rule quiet.
    assert run(repo, "--rule", "custom-nav-header", expected=0)[1]["findings"] == []


def test_custom_top_bar_struct_at_screen_top(repo):
    swift(
        repo,
        """
struct Screen: View {
    var body: some View { VStack { ScreenHeader(); Text("Content") } }
}
struct ScreenHeader: View {
    var body: some View {
        HStack {
            Menu("Settings") { Button("Open") { open() } }
            Spacer()
            ShareLink(item: message)
        }
    }
}
""",
    )
    assert len(run(repo, "--rule", "custom-top-bar", expected=0)[1]["findings"]) == 1


@pytest.mark.parametrize(
    "source",
    [
        TOP_BAR.replace(
            'topBar\n            Text("Content")', 'Text("Content")\n            topBar'
        ),
        TOP_BAR.replace(
            'topBar\n            Text("Content")',
            'Text("Content").toolbar { ToolbarItem { topBar } }',
        ),
        TOP_BAR.replace(
            'topBar\n            Text("Content")', 'Section { topBar; Text("Content") }'
        ),
        TOP_BAR.replace(
            'topBar\n            Text("Content")',
            "ForEach(items) { item in VStack { topBar; Text(item.title) } }",
        ),
        TOP_BAR.replace("Spacer()", 'Text("Title")'),
        TOP_BAR.replace(
            'ShareLink(item: message) { Image(systemName: "square.and.arrow.up") }', 'Text("Title")'
        ),
        TOP_BAR.replace(
            'ShareLink(item: message) { Image(systemName: "square.and.arrow.up") }', ""
        ),
    ],
)
def test_custom_top_bar_requires_screen_position_and_bar_controls(repo, source):
    swift(repo, source)
    assert run(repo, "--rule", "custom-top-bar", expected=0)[1]["findings"] == []


def test_custom_top_bar_does_not_double_count_menu_children(repo):
    swift(
        repo,
        TOP_BAR.replace(
            'Button { settings() } label: { Image(systemName: "gear") }', 'Text("Title")'
        ).replace(
            'ShareLink(item: message) { Image(systemName: "square.and.arrow.up") }',
            'Menu("Settings") { Button("Open") { open() } }',
        ),
    )
    assert run(repo, "--rule", "custom-top-bar", expected=0)[1]["findings"] == []


def test_custom_top_bar_does_not_count_mutually_exclusive_actions(repo):
    source = TOP_BAR.replace(
        'Button { settings() } label: { Image(systemName: "gear") }',
        'if hasPlan { Button("Clear") { clear() } } else { Button("Plan") { expand() } }',
    )
    source = source.replace(
        'ShareLink(item: message) { Image(systemName: "square.and.arrow.up") }', ""
    )
    swift(repo, source)
    assert run(repo, "--rule", "custom-top-bar", expected=0)[1]["findings"] == []


def test_init_baseline_records_current_errors_once(repo):
    swift(repo, 'import SwiftUI\nText("A").font(.system(size: 12))\n')
    run(repo, "--init-baseline", expected=2)  # reason is mandatory
    _, report = run(repo, "--init-baseline", "--reason", "pre-existing debt", expected=0)
    assert report["new"] == [] and report["passed"]
    data = json.loads((repo / ".design-lint-baseline.json").read_text())
    assert data["version"] == 2 and data["entries"][0]["reason"] == "pre-existing debt"
    run(repo, "--init-baseline", "--reason", "again", expected=2)  # never twice
    swift(repo, 'import SwiftUI\nText("B").font(.system(size: 13))\n', file="Other.swift")
    _, report = run(repo, expected=1)
    assert len(report["new"]) == 1 and report["messages"] == []


API_CASES = [
    (
        "fm-generation-error",
        "FoundationModels",
        "App.swift",
        "catch let error as GenerationError {}",
        "catch let error as LanguageModelError {}",
    ),
    (
        "fm-generation-error",
        "FoundationModels",
        "App.swift",
        "case .exceededContextWindowSize: break",
        "if #available(iOS 27, *) { catchError(LanguageModelError.self) } else { catchError(GenerationError.self) }",
    ),
    (
        "fm-sampling-option",
        "FoundationModels",
        "App.swift",
        "GenerationOptions(temperature: f(1), sampling: .greedy)",
        "GenerationOptions(samplingMode: .greedy)",
    ),
    (
        "fm-sampling-option",
        "FoundationModels",
        "App.swift",
        "options.sampling = .greedy",
        "options.samplingMode = .greedy",
    ),
    (
        "fm-adapter",
        "FoundationModels",
        "App.swift",
        "SystemLanguageModel.Adapter()",
        "DynamicProfile()",
    ),
    (
        "fm-adapter",
        "FoundationModels",
        "App.swift",
        "SystemLanguageModel(adapter: adapter)",
        "SystemLanguageModel()",
    ),
    (
        "fm-fixed-context",
        "FoundationModels",
        "App.swift",
        "let limit = 4096",
        "let limit = model.contextSize",
    ),
    ("fm-fixed-context", "FoundationModels", "App.swift", "let limit = 4_096", "let limit = 14096"),
    (
        "fm-session-in-view",
        "FoundationModels",
        "App.swift",
        "struct Screen: View { let session = LanguageModelSession() }",
        "struct Service { let session = LanguageModelSession() }",
    ),
    (
        "fm-session-in-view",
        "FoundationModels",
        "App.swift",
        "struct Screen: Identifiable, View { let session = LanguageModelSession() }",
        "struct Screen: View {}",
    ),
    (
        "fm-required-tools",
        "FoundationModels",
        "App.swift",
        "Profile(toolCallingMode: .required)",
        "let profile = Profile(toolCallingMode: .required)\nprofile.toolCallingMode(.allowed)",
    ),
    (
        "fm-required-tools",
        "FoundationModels",
        "App.swift",
        ".toolCallingMode(.required)",
        ".toolCallingMode(.required)\n.toolCallingMode(.disallowed)",
    ),
    (
        "fm-permissive-guided",
        "FoundationModels",
        "App.swift",
        "let guardrails = .permissiveContentTransformations\nsession.respond(generating: Output.self)",
        "let guardrails = .permissiveContentTransformations\nsession.respond()",
    ),
    (
        "intents-open-app-when-run",
        "AppIntents",
        "App.swift",
        "static var openAppWhenRun = true",
        "static let supportedModes: IntentModes = .foreground",
    ),
    (
        "intents-foreground-continuable",
        "AppIntents",
        "App.swift",
        "struct Action: ForegroundContinuableIntent {}",
        "struct Action: AppIntent { static let supportedModes: IntentModes = .foreground(.dynamic) }",
    ),
    (
        "intents-assistant-macro",
        "AppIntents",
        "App.swift",
        "@AssistantIntent(schema: .notes.createNote) struct Action {}",
        "@AppIntent(schema: .notes.createNote) struct Action {}",
    ),
    (
        "intents-assistant-macro",
        "AppIntents",
        "App.swift",
        "@AssistantEntity(schema: .notes.note) struct Item {}",
        "@AppEntity(schema: .notes.note) struct Item {}",
    ),
    (
        "intents-assistant-macro",
        "AppIntents",
        "App.swift",
        "@AssistantEnum(schema: .notes.kind) enum Kind {}",
        "@AppEnum(schema: .notes.kind) enum Kind {}",
    ),
    (
        "intents-tool-on-siri-schema",
        "AppIntents",
        "App.swift",
        "@AppIntent(schema: .notes.createNote, modes: [.tool]) struct Action {}",
        "@AppIntent(schema: .journal.createEntry, modes: [.tool]) struct Action {}",
    ),
    (
        "intents-internal-indexed",
        "AppIntents",
        "App.swift",
        "@Property(visibility: .internal, indexingKey: f(.title)) var name: String",
        "@Property(visibility: .internal) var name: String\n@Property(indexingKey: .title) var title: String",
    ),
    (
        "intents-internal-indexed",
        "AppIntents",
        "App.swift",
        "@ComputedProperty(customIndexingKey: key, visibility: .internal) var name: String",
        "@DeferredProperty(customIndexingKey: key) var name: String",
    ),
    (
        "intents-snippet-async",
        "AppIntents",
        "App.swift",
        "struct Card: CardSnippet { var body: some View { AsyncImage(url: url) } }",
        "struct Card: CardSnippet { var body: some View { Image(uiImage: image) } }",
    ),
    (
        "intents-snippet-async",
        "AppIntents",
        "App.swift",
        "struct Card: CardSnippet { var body: some View { content.task { load() } } }",
        "content.task { load() }",
    ),
    (
        "intents-tool-parameter-description",
        "AppIntents",
        "App.swift",
        '@AppIntent(schema: .books.read, modes: .tool)\nstruct Action { @Parameter(title: "Book") var book: String }',
        '@AppIntent(schema: .books.read, modes: .tool)\nstruct Action { @Parameter(title: "Book", description: "ISBN") var book: String }',
    ),
    (
        "intents-swiftdata-entity",
        "AppIntents",
        "App.swift",
        "@Model\nfinal class Item: AppEntity {}",
        "@Model final class Record {}\nstruct Item: AppEntity {}",
    ),
    (
        "intents-query-in-intent",
        "AppIntents",
        "App.swift",
        "struct Action: AppIntent { func perform() { if flag { @Query var items: [Item] } } }",
        "struct Action: AppIntent { @Dependency var container: ModelContainer }\nstruct Screen: View { @Query var items: [Item] }",
    ),
    (
        "evals-deprecated-siri-metric",
        "SiriEvaluations",
        "UITests/Eval.swift",
        "let metric = .intentsPass",
        "let metric = .intentsAllPass",
    ),
    ("evals-siri-unit-target", "SiriEvaluations", "Tests/Eval.swift", "", ""),
    (
        "evals-unchecked-errors",
        "Evaluations",
        "Tests/Eval.swift",
        "@Test(.evaluates(Evaluation())) func evaluate() {}",
        "@Test(.evaluates(Evaluation())) func evaluate() { #expect(result.errors.inferenceFailureCount == 0) }",
    ),
    (
        "evals-unchecked-errors",
        "SiriEvaluations",
        "UITests/Eval.swift",
        "@Test(.evaluates(Evaluation())) func evaluate() {}",
        "@Test(.evaluates(Evaluation())) func evaluate() { #expect(result.errors.inferenceFailureCount == 0) }",
    ),
    (
        "evals-siri-parallel",
        "SiriEvaluations",
        "UITests/Eval.swift",
        "@Test(.evaluates(Evaluation())) func evaluate() {}",
        "@Suite(.serialized) struct Suite { @Test(.evaluates(Evaluation())) func evaluate() {} }",
    ),
]


@pytest.mark.parametrize("rule,framework,file,hit,miss", API_CASES)
def test_api_rule_positive_negative_and_import_scope(repo, rule, framework, file, hit, miss):
    swift(repo, f"import {framework}\n{hit}", file)
    findings, _ = lint.scan(repo, rule)
    assert findings and all(f["rule"] == rule for f in findings)
    # No import means no framework-specific rule, even for a matching path/type.
    swift(repo, hit, file)
    assert lint.scan(repo, rule)[0] == []
    # Comments and strings cannot supply API identifiers or an import.
    swift(repo, f'import {framework}\n/* {hit} */\nlet example = """\n{hit}\n"""', file)
    if rule != "evals-siri-unit-target":
        assert lint.scan(repo, rule)[0] == []
    swift(repo, f"import {framework}\n{miss}", file)
    if rule == "evals-siri-unit-target":
        (repo / file).unlink()
        swift(repo, "import SiriEvaluations", "UITest/Eval.swift")
    assert lint.scan(repo, rule)[0] == []


REPO_API_CASES = [
    (
        "fm-no-availability",
        "LanguageModelSession()",
        {"Availability.swift": "let state = SystemLanguageModel.default.availability"},
    ),
    (
        "fm-pcc-entitlement",
        "PrivateCloudComputeLanguageModel()",
        {"App.entitlements": "<key>com.apple.developer.private-cloud-compute</key><true/>"},
    ),
    (
        "fm-no-evals",
        "LanguageModelSession()",
        {
            "Tests/Eval.swift": "import Evaluations\n@Test(.evaluates(MyEvaluation())) func evaluate() {}"
        },
    ),
]


@pytest.mark.parametrize("rule,source,companion", REPO_API_CASES)
def test_repo_api_rule_positive_negative_and_import_scope(repo, rule, source, companion):
    swift(repo, source)
    assert lint.scan(repo, rule)[0] == []
    swift(repo, "// import FoundationModels\n" + source)
    assert lint.scan(repo, rule)[0] == []
    swift(repo, "import FoundationModels\n" + source)
    (finding,) = lint.scan(repo, rule)[0]
    assert finding["file"] == "ContentView.swift"
    assert finding["line"] == (1 if rule == "fm-no-evals" else 2)
    for file, content in companion.items():
        path = repo / file
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    assert lint.scan(repo, rule)[0] == []


@pytest.mark.parametrize(
    "file",
    [
        "Tests/Session.swift",
        "AppTests/Session.swift",
        "UITests/Session.swift",
        "Previews/Session.swift",
    ],
)
def test_test_only_fm_does_not_trigger_repo_requirements(repo, file):
    swift(
        repo,
        "import FoundationModels\nLanguageModelSession()\nPrivateCloudComputeLanguageModel()",
        file,
    )
    for rule, _, _ in REPO_API_CASES:
        assert lint.scan(repo, rule)[0] == []


def test_repo_availability_must_be_production_code(repo):
    swift(repo, "import FoundationModels\nLanguageModelSession()")
    swift(repo, "SystemLanguageModel.default.availability", "Tests/Test.swift")
    swift(repo, '// model.availability\nlet s = "isAvailable"', "Availability.swift")
    assert lint.scan(repo, "fm-no-availability")[0]
    swift(repo, "let available = model.isAvailable", "Availability.swift")
    assert lint.scan(repo, "fm-no-availability")[0] == []


def test_evaluation_rules_run_without_design_rules_in_test_files(repo):
    swift(
        repo,
        'import Evaluations\n@Test(.evaluates(Eval())) func test() { Text("X").fontWeight(.thin) }',
        "AppTests/Evaluation.swift",
    )
    findings, scanned = lint.scan(repo)
    assert scanned == 2
    assert [f["rule"] for f in findings] == ["evals-unchecked-errors"]


@pytest.mark.parametrize(
    "metric", ["intents", "foundEntities", "onScreenEntities", "siriResponse", "skillsLoaded"]
)
def test_all_deprecated_siri_metrics(repo, metric):
    swift(repo, f"import SiriEvaluations\nlet metric = .{metric}Pass", "UITests/Eval.swift")
    assert lint.scan(repo, "evals-deprecated-siri-metric")[0]
    swift(
        repo, f"import SiriEvaluations\nlet metric = .{metric}PercentagePass", "UITests/Eval.swift"
    )
    assert lint.scan(repo, "evals-deprecated-siri-metric")[0] == []


VALID_SKILL = "---\nname: get-weather\ndescription: Get the weather for a city.\n---\nUse the get weather tool.\n"


def skill(repo, text=VALID_SKILL, bundle="App.skillsbundle", name="get-weather", file="SKILL.md"):
    path = repo / bundle / "Skills" / name / file
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


@pytest.mark.parametrize(
    "source",
    [
        "No frontmatter",
        VALID_SKILL.replace("---\nUse", "Use"),
        VALID_SKILL.replace("name:", "name"),
        VALID_SKILL.replace("name: get-weather", "name: Bad_Name"),
        VALID_SKILL.replace("name: get-weather", "name: another-name"),
        VALID_SKILL.replace("name: get-weather", "name: " + "a" * 65),
        VALID_SKILL.replace("name: get-weather\n", ""),
        VALID_SKILL.replace("description: Get the weather for a city.\n", ""),
        VALID_SKILL.replace("Get the weather for a city.", "''"),
        VALID_SKILL.replace("Get the weather for a city.", " "),
        VALID_SKILL.replace("Get the weather for a city.", "x" * 1025),
        VALID_SKILL.replace("Get the weather for a city.", "|\n  Two\n  lines"),
        VALID_SKILL.replace("Get the weather for a city.", "Two\n  lines"),
        VALID_SKILL.replace("Get the weather for a city.", '"Two\\nlines"'),
        VALID_SKILL.replace("Get the weather for a city.", '"unclosed'),
        VALID_SKILL.replace("Get the weather for a city.", "[an, array]"),
        VALID_SKILL.replace("Get the weather for a city.", "null"),
        VALID_SKILL.replace("---\nUse", "extra: value\n---\nUse"),
        VALID_SKILL.replace("---\nUse", "name: get-weather\n---\nUse"),
        VALID_SKILL + "x" * 10001,
    ],
)
def test_app_skill_format_positive_and_negative(repo, source):
    path = skill(repo, source)
    findings, _ = lint.scan(repo, "app-skill-format")
    assert findings and all(f["file"] == path.relative_to(repo).as_posix() for f in findings)
    path.write_text(VALID_SKILL)
    assert lint.scan(repo, "app-skill-format")[0] == []


def test_app_skill_type_names_positive_negative(repo):
    path = skill(repo, VALID_SKILL + "Call GetWeatherIntent now.\n")
    (finding,) = lint.scan(repo, "app-skill-type-names")[0]
    assert finding["line"] == 6
    path.write_text(VALID_SKILL)
    assert lint.scan(repo, "app-skill-type-names")[0] == []
    # Only body text, not YAML descriptions, is checked for Swift type names.
    path.write_text(VALID_SKILL.replace("Get the weather", "GetWeatherIntent gets weather"))
    assert lint.scan(repo, "app-skill-type-names")[0] == []


def test_app_skill_extra_files_missing_skill_and_duplicate_names(repo):
    path = skill(repo)
    extra = skill(repo, "extra", file="resources/extra.txt")
    (finding,) = lint.scan(repo, "app-skill-format")[0]
    assert finding["file"] == extra.relative_to(repo).as_posix()
    extra.unlink()
    path.unlink()
    assert lint.scan(repo, "app-skill-format")[0][0]["message"] == "Missing SKILL.md."
    path.write_text(VALID_SKILL)
    duplicate = skill(repo, bundle="Other.skillsbundle")
    (finding,) = lint.scan(repo, "app-skill-format")[0]
    assert finding["file"] == duplicate.relative_to(repo).as_posix()
    duplicate.write_text(VALID_SKILL.replace("get-weather", "get-current-weather"))
    duplicate.parent.rename(duplicate.parent.with_name("get-current-weather"))
    assert lint.scan(repo, "app-skill-format")[0] == []


def test_skills_skip_build_artifacts_and_have_no_swift_dependency(tmp_path):
    skill(tmp_path, "invalid", bundle="build/Bad.skillsbundle")
    assert lint.scan(tmp_path)[0] == []
    skill(tmp_path, "invalid")
    _, report = run(tmp_path, "--allow-empty", expected=1)
    assert report["findings"][0]["rule"] == "app-skill-format"


@pytest.mark.parametrize(
    "description",
    ['"A city: use its name"', "'Today''s weather'", '"Weather" # comment', "Weather # comment"],
)
def test_skill_yaml_single_line_scalars(repo, description):
    skill(repo, VALID_SKILL.replace("Get the weather for a city.", description))
    assert lint.scan(repo, "app-skill-format")[0] == []


def test_skill_reports_each_problem_with_distinct_identity(repo):
    skill(repo, "---\nname: Bad_Name\n---\n")
    findings, _ = lint.scan(repo, "app-skill-format")
    assert len(findings) == 2
    assert len({f["fingerprint"] for f in findings}) == 2


def test_repo_rules_share_cli_baseline_exceptions_and_fingerprints(repo):
    swift(repo, "import FoundationModels\nLanguageModelSession()")
    _, report = run(repo, "--rule", "fm-no-availability", expected=1)
    (finding,) = report["findings"]
    assert finding["fingerprint"] == lint.fingerprint(
        "fm-no-availability", "ContentView.swift", "LanguageModelSession()"
    )
    run(repo, "--accept", finding["fingerprint"], "--reason", "Fixture compatibility", expected=0)
    swift(repo, "\nimport FoundationModels\nLanguageModelSession()")
    assert (
        run(repo, "--rule", "fm-no-availability", expected=0)[1]["findings"][0]["fingerprint"]
        == finding["fingerprint"]
    )
    swift(repo, "import FoundationModels\nLanguageModelSession()\nlet state = model.availability")
    assert run(repo, "--ratchet", expected=0)[1]["stale_baseline"] == []
    path = skill(repo, "invalid")
    config(repo, {"allow": {"app-skill-format": ["*.skillsbundle/Skills/*/SKILL.md"]}})
    assert run(repo, "--rule", "app-skill-format", expected=0)[1]["findings"] == []
    config(repo, {})
    (finding,) = run(repo, "--rule", "app-skill-format", expected=1)[1]["findings"]
    run(repo, "--accept", finding["fingerprint"], "--reason", "Fixture bundle", expected=0)
    path.write_text(VALID_SKILL)
    assert run(repo, "--ratchet", expected=0)[1]["stale_baseline"] == []


def test_repo_rule_inline_exception(repo):
    swift(
        repo,
        "import FoundationModels\n// design-lint:allow fm-no-availability Caller checks availability\nLanguageModelSession()",
    )
    assert lint.scan(repo, "fm-no-availability")[0] == []


@pytest.mark.parametrize(
    "domain",
    [
        "audio",
        "calendar",
        "camera",
        "clock",
        "mail",
        "maps",
        "messages",
        "notes",
        "phone",
        "photos",
        "reminders",
        "system",
        "video",
    ],
)
def test_siri_tool_schema_domains_and_attribute_boundaries(repo, domain):
    swift(
        repo,
        f"import AppIntents\n@AppIntent(\n schema: .{domain}.action,\n modes: [.tool]\n) struct Action {{}}",
    )
    assert lint.scan(repo, "intents-tool-on-siri-schema")[0]
    swift(
        repo,
        f"import AppIntents\n@AppIntent(schema: .{domain}.action) struct Action {{}}\n@AppIntent(schema: .books.read, modes: [.tool]) struct Other {{}}",
    )
    assert lint.scan(repo, "intents-tool-on-siri-schema")[0] == []


@pytest.mark.parametrize("attribute", ["Property", "ComputedProperty", "DeferredProperty"])
def test_internal_indexed_attribute_balancing(repo, attribute):
    swift(
        repo,
        f'import AppIntents\n@{attribute}(\n title: f("Title"),\n visibility: .internal,\n customIndexingKey: .title\n) var title: String',
    )
    assert lint.scan(repo, "intents-internal-indexed")[0]
    swift(
        repo,
        f"import AppIntents\n@{attribute}(visibility: .internal) var first: String\n@{attribute}(indexingKey: .title) var second: String",
    )
    assert lint.scan(repo, "intents-internal-indexed")[0] == []


@pytest.mark.parametrize("description", ["# just a comment", "]", "}", "bad:", "- item"])
def test_invalid_yaml_scalar_is_not_a_description(repo, description):
    skill(repo, VALID_SKILL.replace("Get the weather for a city.", description))
    assert lint.scan(repo, "app-skill-format")[0]


def test_skill_limits_are_inclusive_and_body_problem_uses_line_one(repo):
    name = "a" * 64
    path = skill(
        repo,
        "---\nname: " + name + "\ndescription: " + "d" * 1024 + "\n---\n" + "b" * 10000,
        name=name,
    )
    assert lint.scan(repo, "app-skill-format")[0] == []
    path.write_text(path.read_text() + "b")
    (finding,) = lint.scan(repo, "app-skill-format")[0]
    assert finding["line"] == 1


def test_valid_yaml_indentation_quotes_and_colon_spacing(repo):
    skill(
        repo,
        VALID_SKILL.replace("name: get-weather", "  'name' : 'get-weather'").replace(
            "description: Get the weather for a city.", '  "description" : "City: specify its name"'
        ),
    )
    assert lint.scan(repo, "app-skill-format")[0] == []


def test_missing_skills_directory_and_nonfolder_skill(repo):
    bundle = repo / "App.skillsbundle"
    bundle.mkdir()
    (finding,) = lint.scan(repo, "app-skill-format")[0]
    assert finding["file"] == "App.skillsbundle/Skills" and finding["line"] == 1
    (bundle / "Skills").mkdir()
    bad = bundle / "Skills" / "bad.txt"
    bad.write_text("invalid")
    (finding,) = lint.scan(repo, "app-skill-format")[0]
    assert finding["file"] == "App.skillsbundle/Skills/bad.txt"
    bad.unlink()
    skill(repo)
    assert lint.scan(repo, "app-skill-format")[0] == []


def test_evaluations_in_skipped_directories_do_not_satisfy_repo_rule(repo):
    swift(repo, "import FoundationModels")
    swift(repo, "import Evaluations", "build/Evaluation.swift")
    swift(repo, 'let example = "import Evaluations"', "Tests/Evaluation.swift")
    assert lint.scan(repo, "fm-no-evals")[0]


def test_repo_rule_human_output_contains_location_and_fix(repo):
    swift(repo, "import FoundationModels\nLanguageModelSession()")
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--path", str(repo), "--rule", "fm-no-availability"],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 1
    assert "fm-no-availability [error]" in result.stdout
    assert "ContentView.swift:2:" in result.stdout and "Fix:" in result.stdout


def test_unknown_symbol(tmp_path):
    (tmp_path / "View.swift").write_text(
        'Image(systemName: "star.fill")\n'
        'Label("Save", systemImage: "bookmark.badge.plus")\n'
        'Image(systemName: done ? "checkmark" : "doc.badge.checkmark")\n'
        'Image(systemName: kind == "movie" ? "film" : name)\n'
        'Text("not.a.symbol")\n'
    )
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--path", str(tmp_path), "--json"],
        capture_output=True,
        text=True,
    )
    hits = [f for f in json.loads(result.stdout)["findings"] if f["rule"] == "unknown-symbol"]
    assert [f["line"] for f in hits] == [2, 3]


@pytest.mark.parametrize("fmt", [plistlib.FMT_BINARY, plistlib.FMT_XML])
def test_symbol_renamed_positive_negative_and_advice(repo, monkeypatch, capsys, fmt):
    aliases = repo / "glyphs"
    aliases.mkdir()
    (aliases / "name_aliases.strings").write_bytes(
        plistlib.dumps({"old.symbol": "new.symbol"}, fmt=fmt)
    )
    monkeypatch.setattr(lint, "SYMBOL_LIST", aliases)
    lint.symbol_aliases.cache_clear()
    try:
        swift(
            repo,
            'Image(systemName: ready ? "new.symbol" : "old.symbol")\n'
            'Label("Action", systemImage: "old.symbol")\n'
            'Image(systemName: kind == "old.symbol" ? "new.symbol" : name)\n'
            'Text("old.symbol")\n// Image(systemName: "old.symbol")',
        )
        assert lint.main(["--path", str(repo), "--rule", "symbol-renamed", "--json"]) == 0
        report = json.loads(capsys.readouterr().out)
        assert report["passed"] and report["new"] == []
        assert [f["line"] for f in report["findings"]] == [1, 2]
        assert all(f["severity"] == "advice" for f in report["findings"])
        assert all('"new.symbol"' in f["message"] for f in report["findings"])
        swift(repo, 'Image(systemName: "new.symbol")\nImage(systemName: dynamicName)')
        assert lint.scan(repo, "symbol-renamed")[0] == []
    finally:
        lint.symbol_aliases.cache_clear()


@pytest.mark.parametrize("content", [None, b"unreadable plist", plistlib.dumps(["not a map"])])
def test_symbol_renamed_missing_or_invalid_list_is_quiet(repo, monkeypatch, content):
    monkeypatch.setattr(lint, "SYMBOL_LIST", repo)
    if content is not None:
        (repo / "name_aliases.strings").write_bytes(content)
    lint.symbol_aliases.cache_clear()
    try:
        swift(repo, 'Image(systemName: "old.symbol")')
        assert lint.scan(repo, "symbol-renamed")[0] == []
    finally:
        lint.symbol_aliases.cache_clear()


@pytest.mark.parametrize(
    "rule",
    [
        "symbol-renamed",
        "symbol-resized",
        "image-only-button-label",
        "hand-built-close",
        "framed-button",
    ],
)
def test_symbol_advice_skips_tests_comments_strings_and_honors_exceptions(repo, monkeypatch, rule):
    monkeypatch.setattr(lint, "symbol_aliases", lambda: {"old.symbol": "new.symbol"})
    source = {
        "symbol-renamed": 'Image(systemName: "old.symbol")',
        "symbol-resized": 'Image(systemName: "star").resizable()',
        "image-only-button-label": 'Button(action: add) { Image(systemName: "plus") }',
        "hand-built-close": 'ToolbarItem { Button("Close", systemImage: "xmark", action: dismiss) }',
        "framed-button": 'Button("Save", action: save).buttonStyle(.glass).frame(height: 44)',
    }[rule]
    # FoundationModels tests are scanned for API rules, but must skip design advice.
    swift(repo, "import FoundationModels\n" + source, "Tests/AdviceTests.swift")
    swift(repo, "// " + source + '\nlet example = #"' + source + '"#')
    assert lint.scan(repo, rule)[0] == []
    swift(repo, f"// design-lint:allow {rule} Intentional fixture\n{source}")
    assert lint.scan(repo, rule)[0] == []
    swift(repo, source)
    config(repo, {"allow": {rule: ["ContentView.swift"]}})
    assert lint.scan(repo, rule)[0] == []


def test_unrelated_modern_error_does_not_suppress_legacy_catch(repo):
    swift(
        repo,
        "import FoundationModels\nfunc legacy() { catchError(GenerationError.self) }\nfunc modern() { catchError(LanguageModelError.self) }",
    )
    assert any(
        x[0] == "fm-generation-error"
        for x in lint.api_hits(
            lint.lexical_views((repo / "ContentView.swift").read_text())[1], "ContentView.swift"
        )
    )


def test_unrelated_tool_mode_does_not_suppress_required(repo):
    code = "import FoundationModels\nlet unrelated = Mode.allowed\nProfile(toolCallingMode: .required)\n"
    assert any(x[0] == "fm-required-tools" for x in lint.api_hits(code, "ContentView.swift"))


def test_symbol_catalog_failure_is_blocking(monkeypatch, tmp_path):
    lint.symbol_names.cache_clear()
    monkeypatch.setattr(lint, "SYMBOL_LIST", tmp_path)
    with pytest.raises(ValueError, match="SF Symbol validation unavailable"):
        list(lint.unknown_symbols('Image(systemName: "star")'))
    lint.symbol_names.cache_clear()


def test_switching_another_profile_cannot_suppress_required():
    code = "import FoundationModels\nlet required = Profile(toolCallingMode: .required)\nother.toolCallingMode(.allowed)\n"
    assert any(x[0] == "fm-required-tools" for x in lint.api_hits(code, "ContentView.swift"))


SURFACES_TABLE = """# Demo design language

## System surfaces
| Surface | Decision | What, or why not |
| --- | --- | --- |
| Siri and App Intents | Adopt | Log a set; the current workout. |
| Live Activities | Skip | Nothing has a start and end people wait on. |
| Spotlight | Adopt | Saved routines. |

## QA
"""


def surface_findings(repo):
    _, data = run(repo, "--allow-empty")
    return [f for f in data["findings"] if f["rule"].startswith("surfaces-")]


def test_surfaces_without_a_plan_is_advice_only(repo):
    swift(repo, "import ActivityKit\nstruct Ride: ActivityAttributes {}\n", "Ride.swift")
    found = surface_findings(repo)
    assert [(f["rule"], f["severity"]) for f in found] == [("surfaces-plan", "advice")]
    assert "Live Activities" in found[0]["message"]


def test_shipped_surface_must_be_adopted_in_the_plan(repo):
    (repo / "DESIGN_LANGUAGE.md").write_text(SURFACES_TABLE)
    swift(repo, "import AppIntents\nstruct LogSet: AppIntent {}\n", "LogSet.swift")
    swift(repo, 'import CoreSpotlight\nlet index = CSSearchableIndex(name: "r")\n', "Index.swift")
    swift(repo, "import ActivityKit\nstruct Ride: ActivityAttributes {}\n", "Ride.swift")
    swift(
        repo, 'import WidgetKit\nlet c = StaticConfiguration(kind: "g") { _ in }\n', "Glance.swift"
    )
    found = {(f["rule"], f["message"]) for f in surface_findings(repo)}
    assert ("surfaces-unplanned", "Live Activities ships but is recorded as Skip.") in found
    assert ("surfaces-unplanned", "Widgets ships but is not in the table.") in found
    assert not any("Siri" in m or "Spotlight" in m for _, m in found)


def test_adopted_surface_without_code_is_advice(repo):
    (repo / "DESIGN_LANGUAGE.md").write_text(SURFACES_TABLE)
    swift(repo, "import AppIntents\nstruct LogSet: AppIntent {}\n", "LogSet.swift")
    found = [(f["rule"], f["file"], f["message"]) for f in surface_findings(repo)]
    assert found == [
        ("surfaces-plan", "DESIGN_LANGUAGE.md", "Spotlight is Adopt but not built yet.")
    ]


def test_consistent_plan_is_clean_and_tests_do_not_count(repo):
    (repo / "DESIGN_LANGUAGE.md").write_text(SURFACES_TABLE)
    swift(repo, "import AppIntents\nstruct LogSet: AppIntent {}\n", "LogSet.swift")
    swift(repo, "import CoreSpotlight\nlet item = CSSearchableItem()\n", "Index.swift")
    swift(
        repo,
        "import AppIntents\nimport ActivityKit\nstruct T: ActivityAttributes {}\n",
        "DemoTests/RideTests.swift",
    )
    assert surface_findings(repo) == []


def test_share_extension_plist_counts_as_sharing(repo):
    (repo / "DESIGN_LANGUAGE.md").write_text(SURFACES_TABLE)
    ext = repo / "ShareExtension"
    ext.mkdir()
    (ext / "Info.plist").write_bytes(
        plistlib.dumps({"NSExtension": {"NSExtensionPointIdentifier": "com.apple.share-services"}})
    )
    found = [(f["rule"], f["message"]) for f in surface_findings(repo)]
    assert ("surfaces-unplanned", "Sharing ships but is not in the table.") in found


def test_control_or_live_activity_bundle_is_not_a_widget(repo):
    swift(
        repo,
        "import WidgetKit\nstruct Bundle: WidgetBundle {}\nstruct C: ControlWidget {}\n"
        "struct Ride: ActivityAttributes {}\nstruct L: Widget { let c = ActivityConfiguration(for: Ride.self) }\n",
        "Bundle.swift",
    )
    message = surface_findings(repo)[0]["message"]
    assert "Controls" in message and "Live Activities" in message and "Widgets" not in message


def test_design_language_under_docs_is_read(repo):
    (repo / "docs").mkdir()
    (repo / "docs/DESIGN_LANGUAGE.md").write_text(SURFACES_TABLE)
    swift(repo, "import AppIntents\nstruct LogSet: AppIntent {}\n", "LogSet.swift")
    found = [(f["rule"], f["file"]) for f in surface_findings(repo)]
    assert found == [("surfaces-plan", "docs/DESIGN_LANGUAGE.md")]


def test_size_class_shell_through_a_named_predicate(repo):
    swift(
        repo,
        "import SwiftUI\nstruct Root: View {\n"
        "    @Environment(\\.horizontalSizeClass) private var horizontalSizeClass\n"
        "    private var usesTabBar: Bool { horizontalSizeClass == .compact || hasHinge }\n"
        "    var body: some View {\n"
        "        if usesTabBar { TabBarNavigation() } else { SidebarNavigation() }\n"
        "    }\n}\n",
        "Root.swift",
    )
    _, data = run(repo, "--rule", "size-class-shell")
    assert [f["line"] for f in data["findings"]] == [6]


def test_named_bool_without_a_shell_is_not_flagged(repo):
    swift(
        repo,
        "import SwiftUI\nstruct Row: View {\n"
        "    @Environment(\\.horizontalSizeClass) private var horizontalSizeClass\n"
        "    private var wide: Bool { horizontalSizeClass == .regular }\n"
        "    var body: some View { if wide { HStack {} } else { VStack {} } }\n}\n",
        "Row.swift",
    )
    _, data = run(repo, "--rule", "size-class-shell", "--allow-empty")
    assert data["findings"] == []


def test_native_check_answers_only_its_own_topic(repo):
    fold = "struct BookFold { let gutter = proxy.reservedRegions(kind: .division) }\n"
    swift(repo, "// native-check: tried Gauge; it can't draw two rings\n" + fold, "Kit.swift")
    _, data = run(repo, "--rule", "fold-helper", "--allow-empty")
    assert [f["rule"] for f in data["findings"]] == ["fold-helper"]
    swift(
        repo,
        "// native-check: tried ArrangementView; it can't sit in a ScrollView\n" + fold,
        "Kit.swift",
    )
    _, data = run(repo, "--rule", "fold-helper", "--allow-empty")
    assert data["findings"] == []


def test_agent_worktree_copies_are_not_scanned(repo):
    swift(repo, "import SwiftUI\nlet s = UIScreen.main.bounds\n", ".claude/worktrees/x/Copy.swift")
    _, data = run(repo, "--rule", "screen-or-idiom", "--allow-empty")
    assert data["findings"] == []
