"""Fixed reviewed revisions of prescribed gas heating and pump accounting."""
ORIGINAL_DEPENDENCY_MAP_SHA256 = '79cc97faa4f0682f2af4b273cff9b06e6d9ebbb2ca973b7b530d4139b4bf8fc9'
PRESERVATION_RECEIPT_SHA256 = '59cc0965c53b2d1fac5b7d32be70af02d61a54ff0fa3d250b139920074d03163'
PREVIOUS_REVIEWED_DEPENDENCIES = {'penb_seasonal_gas.py': '712582672e705a7a7d02f8fbe80d5ecd77fa520dddf2618893d8b3c51c54b9dd',
 'penb_assessment_models.py': 'e14ecccde90acb6126608c04cc3e2d426e79f1a523a18a6cc9bc61a3ab35b758',
 'penb_assessment_calc.py': '70e65189c72cfda84079ecae67ca00dfb98ee99f5b21139311d38c2069fd06b1',
 'penb_verification_scope.py': 'edf7a4db079568a2414293e059a7108562dbf335b44ad7d61e5ae42993e4516d',
 'penb_systems.py': 'fc37b20c6d5f7079f43a9c7178c904e0599e4a4a25ddec66dee5293153bcd4b5',
 'penb_auxiliary.py': '3d9ba812b6b265fd3fce69ce651c5348dbde71d08ae2dc6cfd33457312412984',
 'penb_fuel_basis.py': '3d34726558b3ff16c1013f9de277c58842129ee0c02eb333d664659352ba67e3',
 'penb_normative.py': 'a7fc5be3211de3ea05afa856ca85b85c867f95f9c54d3bcc6ab9624dd2e51e08',
 'models.py': '1895ab28ed700c6435f86e178d1fd9117042f2cc430d1c03386a1fd5c06fdf5f',
 'penb_equipment_metadata.py': 'cc6094ef4f6a4f0bf1022027c4308f889eee9329024ddefaa63316a14b90ee11'}


# Fixed, reviewed bytes only. The prior receipt and map remain immutable.
EARLIER_REVIEWED_DEPENDENCIES = dict(PREVIOUS_REVIEWED_DEPENDENCIES,
    **{'penb_verification_scope.py': '42d3a19626d73f7664c2b6f537d9f9429e59c04f6a37ca4ee4a09a91168f36a9',
       'penb_normative.py': '3a43c9ffaa842e0b986356bd76e6409eedd5d4885d2db2d81c6db3343dc0ef42'})

# Six archived hourly ledgers remain byte-identical. This review covers only
# the existing gas and pump component; it does not accept a complete PENB.
# Evidence: artifacts/penb-atypical-reference-vzt-2026-11-10/gas-method-revision-review.json
REVIEWED_DEPENDENCIES = EARLIER_REVIEWED_DEPENDENCIES | {
    'penb_assessment_models.py': 'df41950b38ceef1225fb597d61f9c397bd8797cf23bc7eab84357a30105994e4',
    'penb_assessment_calc.py': '18e0190937c37103618a16cc3c200e3c5bc1b1f6e53b0078f1b3dab6af9b9c15',
    'penb_verification_scope.py': '54e6a4a7016001f595d3564cbc97d8fbe194a54950b983ab8d17533bc440cfea',
    'penb_systems.py': 'fe35ddf645a48354956d1f45393dffe2ccaf32f1f8faa26bbc643dbbf7d3561c',
    'penb_auxiliary.py': 'd3324e3e96e39f3cb631837bbf481bc32cb77abb3cf5c1c9b691f6c689c2199d',
    'penb_equipment_metadata.py': '46617f9241c72bd0aff3ab771c55ebc88caf1f280168b575506c8ea9f3228267',
}
