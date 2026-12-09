const numbers = new Intl.NumberFormat("cs-CZ", {maximumFractionDigits:2});

export const ResultOverview = {
  props: {output: {type:Object, required:true}},
  methods: {fmt: value => value == null ? "—" : numbers.format(value)},
  template: `
    <div class="grade-overview" v-if="output.energy_class">
      <div>
        <h3>Energetická třída {{output.energy_class}}</h3>
        <p v-if="output.specialist_class">Průkaz specialisty · {{output.specialist_class}}</p>
      </div>
      <div class="grade-scale" aria-hidden="true">
        <span v-for="grade in 'ABCDEFG'" :key="grade" :class="['grade-'+grade, {selected:grade===output.energy_class}]">{{grade}}</span>
      </div>
    </div>
    <h3 class="results-heading">{{output.reference_available?'Porovnání s průkazem specialisty':'Výsledky výpočtu'}}</h3>
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Ukazatel</th>
            <th>Výpočet</th>
            <th v-if="output.reference_available">Specialista</th>
            <th v-if="output.reference_available">Rozdíl</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="r in output.rows" :key="r.label">
            <th>
              {{r.label}}
              <small>{{r.unit}}</small>
            </th>
            <td data-title="Výpočet">{{fmt(r.value)}}<template v-if="r.grade"> · {{r.grade}}</template></td>
            <template v-if="output.reference_available">
              <td data-title="Specialista">{{fmt(r.reference)}}<template v-if="r.specialist_grade"> · {{r.specialist_grade}}</template></td>
              <td data-title="Rozdíl">{{r.value==null||r.reference==null?'—':fmt(r.value-r.reference)}}</td>
            </template>
          </tr>
        </tbody>
      </table>
    </div>
  `,
};
