"""Affine math and schema compatibility; synthetic images are test fixtures only."""
from dataclasses import asdict, replace
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from worldforge.georeferencing import ControlPoint, ReferenceLayer, fit_affine, validate_reference
from worldforge.project import Editor, Project
from worldforge.storage import (ProjectError, SaveConflict, decode_project, encode_project,
                                load_project, save_project)


def points():
    return tuple(ControlPoint(x, y, 5+.1*x+.02*y, 60-.01*x-.08*y)
                 for x, y in ((0, 0), (200, 0), (0, 100), (200, 100), (70, 30)))


def reference(path='historical.png'):
    return ReferenceLayer(str(path), 'Test fixture, not a historical map', image_sha256='a'*64,
                          width=200, height=100, control_points=points(),
                          transform=fit_affine(points()).coefficients)


class RegistrationMathTests(unittest.TestCase):
    def test_affine_recovers_translation_rotation_shear_and_y_direction(self):
        fit = fit_affine(points())
        for actual, expected in zip(fit.coefficients, (.1, .02, 5, .01, .08, -60)):
            self.assertAlmostEqual(actual, expected, places=11)
        self.assertLess(fit.rms, 1e-11)
        self.assertEqual(len(fit.residuals), 5)

    def test_bad_points_and_singular_transforms_rejected(self):
        cases = [points()[:2], (ControlPoint(1, 1, 5, 6),)*3,
                 tuple(ControlPoint(x, x, x, x) for x in (0, 1, 2)),
                 tuple(ControlPoint(x, y, x, 10) for x, y in ((0, 0), (10, 0), (0, 10))),
                 (ControlPoint(float('nan'), 0, 0, 0), *points()),
                 (ControlPoint(1e308, 0, 0, 0), *points()),
                 (ControlPoint(0, 0, 181, 0), *points())]
        for case in cases:
            with self.subTest(case=case), self.assertRaises(ValueError):
                fit_affine(case)

    def test_normalization_handles_large_pixel_offsets(self):
        shifted = tuple(replace(p, pixel_x=p.pixel_x+1e7, pixel_y=p.pixel_y+2e7) for p in points())
        fit = fit_affine(shifted)
        self.assertLess(fit.rms, 1e-8)

    def test_extra_points_report_error_instead_of_exact_three_point_claim(self):
        noisy = list(points())
        noisy[-1] = replace(noisy[-1], latitude=noisy[-1].latitude+3)
        fit = fit_affine(noisy)
        self.assertGreater(fit.rms, .25)
        self.assertGreater(max(fit.residuals), .25)

    def test_metadata_bounds_and_transform_consistency(self):
        good = reference()
        self.assertIs(validate_reference(good), good)
        for bad in (replace(good, opacity=2), replace(good, year=True),
                    replace(good, visible=1), replace(good, stack='unknown'),
                    replace(good, transform=(1, 0, 0, 0, 1, 0)),
                    replace(good, control_points=(ControlPoint(-1, 0, 0, 0),))):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate_reference(bad)


class ReferenceStorageTests(unittest.TestCase):
    def test_schema4_roundtrip_and_reference_undo_redo(self):
        editor = Editor(Project(), ('a',))
        layer = reference()
        editor.set_reference_layers([layer])
        cid, _ = editor.create_country('Country', '#123456')
        editor.assign('a', cid)
        encoded = encode_project(editor.project)
        self.assertEqual(json.loads(encoded)['schema_version'], 4)
        loaded = decode_project(encoded)
        self.assertEqual(loaded.reference_layers, [layer])
        self.assertEqual(loaded.ownership, {'a': cid})
        editor.undo()
        editor.undo()
        editor.undo()
        self.assertEqual(editor.project.reference_layers, [])
        editor.redo()
        self.assertEqual(editor.project.reference_layers, [layer])

    def test_relative_paths_save_as_and_missing_images_preserved(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            image = root/'maps'/'missing.png'
            project = Project(reference_layers=[reference(image)])
            path = root/'first.json'
            save_project(path, project)
            stored = json.loads(path.read_bytes())['payload']['reference_layers'][0]['image_path']
            self.assertFalse(Path(stored).is_absolute())
            restored, token = load_project(path, project.dataset, ())
            self.assertEqual(restored.reference_layers[0].image_path, str(image.resolve()))
            (root/'nested').mkdir()
            second = root/'nested'/'second.json'
            save_project(second, restored)
            restored_again, _ = load_project(second, project.dataset, ())
            self.assertEqual(restored_again.reference_layers, restored.reference_layers)
            self.assertEqual(project.reference_layers[0].image_path, str(image))
            with self.assertRaises(SaveConflict):
                save_project(path, project)

    def test_old_schema_still_readable_and_no_references_added(self):
        payload = encode_project(Project())
        self.assertEqual(json.loads(payload)['schema_version'], 1)
        self.assertEqual(decode_project(payload).reference_layers, [])
        legacy = Path(__file__).parent/'fixtures'/'v03-project.json'
        self.assertEqual(decode_project(legacy.read_bytes()).reference_layers, [])

    def test_malformed_reference_and_duplicate_ids_fail_with_valid_checksum(self):
        for mutate in (lambda layers: layers.append(layers[0]),
                       lambda layers: layers[0].update(opacity='nan'),
                       lambda layers: layers[0].update(transform=[1, 0, 0, 0, 1, 0]),
                       lambda layers: layers[0].update(control_points=[{'pixel_x': 1}])):
            envelope = json.loads(encode_project(Project(reference_layers=[reference()])))
            mutate(envelope['payload']['reference_layers'])
            raw = json.dumps(envelope['payload'], ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
            envelope['sha256'] = hashlib.sha256(raw).hexdigest()
            with self.assertRaises(ProjectError):
                decode_project(json.dumps(envelope).encode())


if __name__ == '__main__':
    unittest.main()
